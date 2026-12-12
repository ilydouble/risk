import { FileText } from "lucide-react";
import type { components } from "@/shared/api/generated/schema";
import { useLang } from "@/shared/lib/useLang";
import { DownloadCreditReport } from "./DownloadCreditReport";

type Reference = components["schemas"]["CreditReportReference"];

export function CreditReportCard({ report }: { report: Reference }) {
  const { pick } = useLang();
  const title = pick("企业信用风险报告", "Company credit risk report");
  return <section aria-label={title}
    className="flex flex-wrap items-center gap-4 rounded-xl border border-primary-500/20 bg-primary-500/5 p-4">
    <div className="rounded-lg bg-primary-500/10 p-3 text-primary-600">
      <FileText size={22} aria-hidden="true" />
    </div>
    <div className="min-w-0 flex-1 basis-64 space-y-1">
      <h3 className="break-words text-sm font-medium text-foreground-800">{report.company} · {title}</h3>
      <p className="text-xs text-foreground-600">
        {report.category} · {report.modelCommentary
          ? pick("含内网模型评述", "Local model commentary")
          : pick("本地规则摘要", "Rule-based summary")}
      </p>
      <p className="break-all text-xs text-foreground-400">
        {report.filename} · {Math.ceil(report.sizeBytes / 1024)} KB
      </p>
    </div>
    <DownloadCreditReport source={{ kind: "saved", reportId: report.reportId }} />
  </section>;
}
