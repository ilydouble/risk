import { http } from "@/shared/api/http";
import type { RequestCreditReport, ResponseCreditReport } from "@/shared/api/generated/schema";

export const requestCreditReport = http.post<RequestCreditReport, ResponseCreditReport>(
  "/report/credit",
);
