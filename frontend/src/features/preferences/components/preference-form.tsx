import * as React from "react";

import { CheckboxGroup } from "@/components/ui/checkbox-group";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  JOB_TYPES,
  REMOTE_OPTIONS,
  type JobType,
  type RemoteOption,
} from "@/features/jobs/consts";
import type { PreferenceFormValues } from "@/features/preferences/utils";

type Props = {
  values: PreferenceFormValues;
  onChange: (values: PreferenceFormValues) => void;
  disabled?: boolean;
};

export function PreferenceFormFields({ values, onChange, disabled }: Props) {
  function update<K extends keyof PreferenceFormValues>(
    key: K,
    value: PreferenceFormValues[K],
  ) {
    onChange({ ...values, [key]: value });
  }

  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field className="sm:col-span-2" label="Judul" htmlFor="pref-title">
        <Input
          id="pref-title"
          value={values.title}
          disabled={disabled}
          onChange={(e) => update("title", e.target.value)}
          placeholder="cth. Senior Backend Engineer"
        />
      </Field>

      <Field label="Tipe pekerjaan" htmlFor="pref-job-type">
        <CheckboxGroup<JobType>
          name="pref-job-type"
          options={JOB_TYPES}
          values={values.job_type}
          disabled={disabled}
          onChange={(next) => update("job_type", next)}
        />
        <p className="text-xs text-muted-foreground">Kosongin = semua tipe</p>
      </Field>

      <Field label="Remote" htmlFor="pref-remote">
        <CheckboxGroup<RemoteOption>
          name="pref-remote"
          options={REMOTE_OPTIONS}
          values={values.remote_option}
          disabled={disabled}
          onChange={(next) => update("remote_option", next)}
        />
        <p className="text-xs text-muted-foreground">Kosongin = semua opsi</p>
      </Field>
    </div>
  );
}

function Field({
  label,
  htmlFor,
  hint,
  className,
  children,
}: {
  label: string;
  htmlFor: string;
  hint?: string;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={["space-y-1.5", className].filter(Boolean).join(" ")}>
      <Label htmlFor={htmlFor}>{label}</Label>
      {children}
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
