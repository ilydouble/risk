import { Download, LoaderCircle } from "lucide-react";
import { useState } from "react";
import type { RequestCreditReport } from "@/shared/api/generated/schema";
import { handleApiError } from "@/shared/api/http";
import { useLang } from "@/shared/lib/useLang";
import { requestCreditReport } from "../api/creditReport";

export function DownloadCreditReport({ source }: RequestCreditReport) {
  const { pick } = useLang();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function download() {
    setBusy(true);
    setMessage("");
    try {
      const result = await requestCreditReport({ source });
      const bytes = Uint8Array.from(atob(result.pdfBase64), char => char.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = result.filename;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 30000);
      setMessage(result.modelCommentary
        ? pick("已生成，含内网模型评述", "Generated with local model commentary")
        : pick("已生成，采用本地规则摘要", "Generated with a rule-based summary"));
    } catch (error) {
      const missing = pick("预测记录已不可用，请刷新后重试。", "Prediction unavailable. Refresh and retry.");
      setMessage(handleApiError(error, {
        REPORT_SOURCE_NOT_FOUND: missing, MODELING_RESOURCE_NOT_FOUND: missing,
      }));
    } finally {
      setBusy(false);
    }
  }

  return <div className="flex flex-wrap items-center gap-2 text-xs">
    <button type="button" disabled={busy} onClick={() => void download()}
      className="inline-flex items-center gap-2 rounded-md bg-primary-500 px-3 py-2 font-medium text-white disabled:opacity-60">
      {busy ? <LoaderCircle size={15} className="animate-spin" /> : <Download size={15} />}
      {busy ? pick("正在生成报告…", "Generating report…") : pick("下载信用风险报告 PDF", "Download risk report (Chinese PDF)")}
    </button>
    <span role="status" className="text-foreground-500">{message}</span>
  </div>;
}
