import { http } from "@/shared/api/http";
import type { RequestGetGraph, ResponseGetGraph, RequestGetDatasetGraph, ResponseGetDatasetGraph } from "@/shared/api/generated/schema";
import type { RequestGetDatasetKnowledge, ResponseGetDatasetKnowledge } from "@/shared/api/generated/schema";

export const requestGetGraph = http.post<RequestGetGraph, ResponseGetGraph>("/graph/get");

export const requestGetDatasetGraph = http.post<RequestGetDatasetGraph, ResponseGetDatasetGraph>("/graph/dataset");

export const requestGetDatasetKnowledge = http.post<RequestGetDatasetKnowledge, ResponseGetDatasetKnowledge>("/graph/dataset-knowledge");
