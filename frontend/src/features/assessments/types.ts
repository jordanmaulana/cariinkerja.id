import type { JobType, RemoteOption } from "@/features/jobs/consts";

export type AssessmentStatus =
  | "new"
  | "seen"
  | "applied"
  | "rejected"
  | "accepted";

export type AssessmentJob = {
  id: string;
  title: string;
  company: string | null;
  location: string | null;
  url: string;
  job_type: JobType | null;
  remote_option: RemoteOption | null;
  is_expired: boolean;
  source: string | null;
};

export type AssessmentPreference = {
  id: string;
  title: string | null;
};

export type Assessment = {
  id: string;
  status: AssessmentStatus;
  score: number;
  verdict: string | null;
  created_on: string;
  job: AssessmentJob;
  preference: AssessmentPreference;
  soft_skill_match: string[];
  soft_skill_gap: string[];
  hard_skill_match: string[];
  hard_skill_gap: string[];
};

export type AssessmentListParams = {
  statuses?: AssessmentStatus[];
  jobTypes?: JobType[];
  remoteOptions?: RemoteOption[];
  minScore?: number;
  q?: string;
  preference?: string;
  page?: number;
  pageSize?: number;
};

export type AssessmentListPage = {
  count: number;
  page: number;
  page_size: number;
  num_pages: number;
  results: Assessment[];
};

// URL search params of /assessments/ (also carried into the detail page).
export type AssessmentsSearch = {
  status?: AssessmentStatus[];
  status_all?: boolean;
  job_type?: JobType[];
  remote_option?: RemoteOption[];
  min_score?: number;
  q?: string;
  preference?: string;
  page?: number;
};
