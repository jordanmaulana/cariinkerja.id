import logging

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.core.validators import URLValidator
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from assessment.tasks import crawl_and_assess_preference
from core.mixins import SuperuserRequiredMixin
from core.realtime import publish, user_channel
from jobs.scrapers import scraper_for_url
from jobs.url_builders import build_crawl_urls
from profiles.consts import Status
from profiles.models import Preference, Profile
from profiles.services import ingest_linkedin
from profiles.tasks import crawl_linkedin_for_profile

logger = logging.getLogger(__name__)


class ProfileListView(SuperuserRequiredMixin, View):
    def get(self, request):
        q = request.GET.get("q", "").strip()
        qs = Profile.objects.annotate(preference_count=Count("preferences")).order_by(
            "-created_on"
        )
        if q:
            qs = qs.filter(full_name__icontains=q)

        paginator = Paginator(qs, 20)
        profiles = paginator.get_page(request.GET.get("page", 1))
        total_count = Profile.objects.count()

        context = {
            "profiles": profiles,
            "q": q,
            "total_count": total_count,
        }
        return render(request, "profiles/list.html", context)


class ProfileDetailView(SuperuserRequiredMixin, View):
    def _get(self, pk):
        return get_object_or_404(Profile, pk=pk)

    def _render(self, request, profile):
        return render(
            request,
            "profiles/detail.html",
            {
                "profile": profile,
                "preferences": profile.preferences.order_by("-created_on"),
            },
        )

    def get(self, request, pk):
        return self._render(request, self._get(pk))

    def post(self, request, pk):
        profile = self._get(pk)
        full_name = request.POST.get("full_name", "").strip()
        linkedin_url = request.POST.get("linkedin_url", "").strip()
        bio = request.POST.get("bio", "").strip()
        linkedin_raw = request.POST.get("linkedin_raw", "").strip()
        full_profile = request.POST.get("full_profile", "").strip()
        override = request.POST.get("manual_full_profile_override") == "1"

        if linkedin_url:
            try:
                URLValidator()(linkedin_url)
            except ValidationError:
                messages.error(request, "Invalid LinkedIn URL.")
                return self._render(request, profile)

        update_fields = ["full_name", "linkedin_url", "bio", "updated_on"]
        profile.full_name = full_name or None
        profile.linkedin_url = linkedin_url or None
        profile.bio = bio or None

        run_ingest = (
            not override
            and linkedin_raw
            and linkedin_raw != (profile.linkedin_raw or "")
        )

        if run_ingest:
            try:
                result = ingest_linkedin(linkedin_raw)
            except Exception as exc:
                logger.exception("LinkedIn ingest failed for profile=%s", profile.pk)
                messages.error(request, f"LinkedIn ingest failed: {exc}")
                profile.linkedin_raw = linkedin_raw
                profile.save(update_fields=update_fields + ["linkedin_raw"])
                return self._render(request, profile)
            profile.linkedin_raw = linkedin_raw
            profile.full_profile = result.cleaned_full_profile or None
            profile.open_to_work = result.open_to_work
            profile.linkedin_quality_ok = not result.is_sparse
            profile.linkedin_quality_reason = (
                result.sparse_reason or result.quality_notes or ""
            )
            profile.linkedin_ingested_at = timezone.now()
            update_fields += [
                "linkedin_raw",
                "full_profile",
                "open_to_work",
                "linkedin_quality_ok",
                "linkedin_quality_reason",
                "linkedin_ingested_at",
            ]
        else:
            if override:
                profile.full_profile = full_profile or None
                update_fields.append("full_profile")
            if linkedin_raw and linkedin_raw != (profile.linkedin_raw or ""):
                profile.linkedin_raw = linkedin_raw
                update_fields.append("linkedin_raw")

            new_open_to_work = request.POST.get("open_to_work") == "1"
            if new_open_to_work != profile.open_to_work:
                profile.open_to_work = new_open_to_work
                update_fields.append("open_to_work")

        with transaction.atomic():
            profile.save(update_fields=update_fields)

        messages.success(request, "Profile updated.")
        return redirect("profile_detail", pk=profile.pk)


class ProfileReingestLinkedinView(SuperuserRequiredMixin, View):
    def post(self, request, pk):
        profile = get_object_or_404(Profile, pk=pk)
        if not profile.linkedin_url:
            messages.error(request, "Profile has no LinkedIn URL.")
        else:
            crawl_linkedin_for_profile.delay(profile.id)
            messages.success(request, "LinkedIn re-ingest queued.")
        return redirect("profile_detail", pk=profile.pk)


class ProfileRegenerateFullProfileView(SuperuserRequiredMixin, View):
    """Re-run the LLM against the stored linkedin_raw. No Apify, no crawl.

    ProfileDetailView.post only runs the ingest when the pasted raw *differs*
    from what is stored, so re-submitting the same paste is a no-op. This is
    the escape hatch for that. linkedin_raw is read-only here.
    """

    def post(self, request, pk):
        profile = get_object_or_404(Profile, pk=pk)
        if not profile.linkedin_raw:
            messages.error(request, "No LinkedIn raw paste to regenerate from.")
            return redirect("profile_detail", pk=profile.pk)

        try:
            result = ingest_linkedin(profile.linkedin_raw)
        except Exception as exc:
            logger.exception(
                "Regenerate full_profile failed for profile=%s", profile.pk
            )
            messages.error(request, f"Regenerate failed: {exc}")
            return redirect("profile_detail", pk=profile.pk)

        profile.full_profile = result.cleaned_full_profile or None
        profile.open_to_work = result.open_to_work
        profile.linkedin_quality_ok = not result.is_sparse
        profile.linkedin_quality_reason = (
            result.sparse_reason or result.quality_notes or ""
        )
        profile.linkedin_ingested_at = timezone.now()
        with transaction.atomic():
            profile.save(
                update_fields=[
                    "full_profile",
                    "open_to_work",
                    "linkedin_quality_ok",
                    "linkedin_quality_reason",
                    "linkedin_ingested_at",
                    "updated_on",
                ]
            )

        messages.success(request, "Full profile regenerated from stored raw.")
        return redirect("profile_detail", pk=profile.pk)


class PreferenceListView(SuperuserRequiredMixin, View):
    def get(self, request):
        selected_status = request.GET.get("status") or ""
        qs = Preference.objects.select_related("profile").order_by("-created_on")
        if selected_status and selected_status in Status.values:
            qs = qs.filter(status=selected_status)

        paginator = Paginator(qs, 20)
        preferences = paginator.get_page(request.GET.get("page", 1))

        counts_rows = Preference.objects.values("status").annotate(count=Count("id"))
        counts_by_status = {row["status"]: row["count"] for row in counts_rows}
        status_tabs = [
            {"value": value, "label": label, "count": counts_by_status.get(value, 0)}
            for value, label in Status.choices
        ]
        total_count = sum(counts_by_status.values())

        context = {
            "preferences": preferences,
            "status_tabs": status_tabs,
            "selected_status": selected_status,
            "total_count": total_count,
        }
        return render(request, "preferences/list.html", context)


class PreferenceDetailView(SuperuserRequiredMixin, View):
    def _get(self, pk):
        return get_object_or_404(
            Preference.objects.select_related("profile__user"), pk=pk
        )

    def _render(self, request, pref):
        qs = pref.assessments.select_related("job").order_by("-created_on")
        page_obj = Paginator(qs, 20).get_page(request.GET.get("page", 1))
        return render(
            request,
            "preferences/detail.html",
            {
                "preference": pref,
                "profile": pref.profile,
                "status_choices": Status.choices,
                "crawl_urls_text": "\n".join(pref.crawl_urls or []),
                "assessments": page_obj,
            },
        )

    def get(self, request, pk):
        pref = self._get(pk)
        return self._render(request, pref)

    def post(self, request, pk):
        pref = self._get(pk)
        raw_urls = request.POST.get("crawl_urls", "")
        urls = [line.strip() for line in raw_urls.splitlines() if line.strip()]
        status = request.POST.get("status", "").strip()
        override_quality = request.POST.get("override_quality_gate") == "1"

        validator = URLValidator()
        for url in urls:
            try:
                validator(url)
            except ValidationError:
                messages.error(request, f"Invalid URL: {url}")
                return self._render(request, pref)
            if scraper_for_url(url)[0] is None:
                messages.error(
                    request,
                    f"No scraper available for URL: {url}",
                )
                return self._render(request, pref)

        if status not in Status.values:
            messages.error(request, "Invalid status.")
            return self._render(request, pref)

        moving_to_running = pref.status != Status.RUNNING and status == Status.RUNNING
        if (
            moving_to_running
            and not pref.profile.linkedin_quality_ok
            and not override_quality
        ):
            reason = pref.profile.linkedin_quality_reason or "no reason recorded"
            messages.error(
                request,
                f"LinkedIn marked sparse: {reason}. Re-ingest the profile or "
                "tick 'Override quality gate' to proceed.",
            )
            return self._render(request, pref)

        with transaction.atomic():
            pref.crawl_urls = urls
            pref.status = status
            pref.save(
                update_fields=[
                    "crawl_urls",
                    "status",
                    "updated_on",
                ]
            )

        user_id = getattr(getattr(pref.profile, "user", None), "id", None)
        if user_id is not None:
            publish(
                user_channel(user_id),
                {
                    "event": "preference.status_changed",
                    "preference_id": pref.id,
                    "status": pref.status,
                },
            )

        messages.success(request, "Preference updated.")
        return redirect("preference_detail", pk=pref.pk)


class PreferenceCrawlNowView(SuperuserRequiredMixin, View):
    def post(self, request, pk):
        pref = get_object_or_404(Preference, pk=pk)
        # Merge in the standard URL set (boards added since the preference was
        # created) while keeping any hand-added URLs. Saved before .delay() so
        # the worker reads the merged list.
        saved = pref.crawl_urls or []
        added = [
            u
            for u in build_crawl_urls(pref.title, pref.job_type, pref.remote_option)
            if u not in saved
        ]
        if added:
            pref.crawl_urls = saved + added
            pref.save(update_fields=["crawl_urls", "updated_on"])
        if not pref.crawl_urls:
            messages.error(
                request,
                "Preference has no crawl_urls and no title — fill one first.",
            )
        else:
            crawl_and_assess_preference.delay(pref.id, reassess_existing=True)
            note = f" (added {len(added)} new crawl URL(s))" if added else ""
            messages.success(
                request,
                f"Queued crawl + assessment for {pref}{note}. "
                "Jobs already assessed for this preference will be re-assessed.",
            )
        return redirect("preference_detail", pk=pref.pk)


class PreferenceRegenerateUrlsView(SuperuserRequiredMixin, View):
    def post(self, request, pk):
        pref = get_object_or_404(Preference, pk=pk)
        urls = build_crawl_urls(pref.title, pref.job_type, pref.remote_option)
        if not urls:
            messages.error(request, "Preference has no title — cannot regenerate.")
            return redirect("preference_detail", pk=pref.pk)
        pref.crawl_urls = urls
        pref.save(update_fields=["crawl_urls", "updated_on"])
        messages.success(request, f"Regenerated {len(urls)} crawl URL(s).")
        return redirect("preference_detail", pk=pref.pk)


class PreferenceRegenerateAllUrlsView(SuperuserRequiredMixin, View):
    def post(self, request):
        updated = 0
        skipped = 0
        to_update = []
        for pref in Preference.objects.all():
            urls = build_crawl_urls(pref.title, pref.job_type, pref.remote_option)
            if not urls:
                skipped += 1
                continue
            pref.crawl_urls = urls
            to_update.append(pref)
            updated += 1
        if to_update:
            with transaction.atomic():
                Preference.objects.bulk_update(to_update, ["crawl_urls", "updated_on"])
        messages.success(
            request,
            f"Regenerated crawl URLs for {updated} preference(s)"
            + (f"; skipped {skipped} without a title." if skipped else "."),
        )
        return redirect("preference_list")
