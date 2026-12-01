import { Link, createFileRoute, useLocation } from "@tanstack/react-router"
import { ArrowLeft } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import {
  useAssessment,
  useUpdateAssessmentStatusDetailMutation,
} from "@/features/assessments/hooks"
import { AssessmentDetail } from "@/features/assessments/components/assessment-detail"
import { STATUS_LABEL, STATUS_VARIANT } from "@/features/assessments/consts"
import type { AssessmentsSearch } from "@/features/assessments/types"

export const Route = createFileRoute("/assessments/$id")({
  head: () => ({ meta: [{ title: "Detail Loker — cariinkerja.id" }] }),
  component: AssessmentDetailPage,
})

function AssessmentDetailPage() {
  const { id } = Route.useParams()
  const query = useAssessment(id)
  const mutation = useUpdateAssessmentStatusDetailMutation(id)
  const locationState = useLocation({
    select: (l) => l.state as { fromSearch?: AssessmentsSearch } | undefined,
  })
  const fromSearch = locationState?.fromSearch

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-2">
        <Button asChild variant="ghost" size="sm">
          <Link to="/assessments" search={fromSearch ?? {}}>
            <ArrowLeft className="size-4" />
            Kembali ke loker tersedia
          </Link>
        </Button>
        {query.data && (
          <Badge variant={STATUS_VARIANT[query.data.status]}>
            {STATUS_LABEL[query.data.status]}
          </Badge>
        )}
      </div>

      {query.isLoading && <Skeleton className="h-96 w-full" />}
      {query.isError && (
        <Card>
          <CardContent className="py-6 text-sm text-destructive">
            Gagal memuat loker. Mungkin lokernya tidak ada atau kamu tidak punya akses.
          </CardContent>
        </Card>
      )}

      {query.data && (
        <AssessmentDetail
          assessment={query.data}
          isPending={mutation.isPending}
          onAction={(next) => mutation.mutate(next)}
        />
      )}
    </div>
  )
}
