import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { requestGetDatasetKnowledge } from "@/entities/graph/api/graphApi";
import { useEnterpriseSource } from "@/features/enterprise-browser/model/useEnterpriseSource";
import type { ResponseGetDatasetKnowledge } from "@/shared/api/generated/schema";
import { handleApiError } from "@/shared/api/http";
import { useLang } from "@/shared/lib/useLang";
import Card from "@/shared/ui/Card";
import StatCard from "@/shared/ui/StatCard";
import { GraphView } from "@/shared/ui/graph";
import { chartPalette } from "@/shared/config/theme/palette";
import BusinessIndicatorHierarchy from "./BusinessIndicatorHierarchy";

function DatasetKnowledge({ datasetId }: { datasetId: string }) {
  const { pick } = useLang();
  const [data, setData] = useState<ResponseGetDatasetKnowledge>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    requestGetDatasetKnowledge({ datasetId }).then(response => {
      if (active) { setData(response); setError(""); }
    }).catch(cause => {
      if (active) setError(handleApiError(cause));
    });
    return () => { active = false; };
  }, [datasetId, attempt]);
  if (error) return <div role="alert" className="space-y-2 p-4 text-sm">
    <p>{error}</p>
    <button type="button" className="text-primary-500" onClick={() => {
      setError(""); setAttempt(value => value + 1);
    }}>{pick("重试", "Retry")}</button>
  </div>;
  if (!data) return <p role="status" className="p-4 text-sm">{pick("正在汇总数据集…", "Aggregating dataset…")}</p>;
  const count = (value: number) => value.toLocaleString(pick("zh-CN", "en-GB"));
  const stats = [
    [pick("企业", "Companies"), data.companyCount, "ri-building-2-line"],
    [pick("企业观测", "Observations"), data.observationCount, "ri-calendar-event-line"],
    [pick("人员", "People"), data.counts.person ?? 0, "ri-user-line"],
    [pick("普通关系", "Relations"), data.counts.edge ?? 0, "ri-share-line"],
    [pick("群组", "Groups"), data.counts.hyperedge ?? 0, "ri-group-line"],
    [pick("事件", "Events"), data.counts.event ?? 0, "ri-flag-line"],
  ] as const;
  const relationships = [...data.relationshipTypes];
  if (data.otherRelationshipCount) {
    relationships.push({ kind: "other", label: pick("其余类型", "Other types"), count: data.otherRelationshipCount });
  }
  const max = Math.max(1, ...relationships.map(item => item.count));
  const relationKinds: Record<string, string> = {
    edge: pick("普通关系", "Relation"), hyperedge: pick("群组", "Group"),
    event: pick("事件", "Event"), other: pick("合计", "Subtotal"),
  };
  const groupColors: Record<string, string> = {
    edge: chartPalette.primary, hyperedge: chartPalette.accent, event: chartPalette.riskHigh,
  };
  const groupId = (item: { kind: string; label: string }) => item.kind + ":" + item.label;
  const graphNodes = [{ id: "dataset", label: data.datasetName },
    ...relationships.map(item => ({
      id: groupId(item), label: item.label + " · " + count(item.count),
      color: groupColors[item.kind],
    }))];
  const graphEdges = relationships.map(item => ({
    id: "relation:" + groupId(item), source: "dataset", target: groupId(item), directed: false,
  }));
  return <div className="space-y-5">
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
      {stats.map(([label, value, icon]) => <StatCard key={label} label={label} value={count(value)}
        icon={icon} delta={data.datasetName} tone="primary" />)}
    </div>
    <BusinessIndicatorHierarchy data={data} />
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)]">
      <Card title={pick("知识图谱关系分布", "Knowledge graph relationships")} icon="ri-node-tree"
        subtitle={pick("每个图节点代表一种关系类型，点击查看对应记录数。", "Each graph node is a relationship type. Select one to inspect its count.")}
        bodyClassName="space-y-4 p-4">
        {relationships.length > 0 && <GraphView nodes={graphNodes} edges={graphEdges}
          centerId="dataset" height={290} selectedId={selected} onSelect={setSelected}
          ariaLabel={pick("数据集关系类型聚合图", "Dataset relationship types graph")} />}
        {relationships.length ? relationships.map(item => (
          <div key={groupId(item)} className={selected === groupId(item) ? "rounded bg-primary-500/10 p-2" : undefined}>
            <div className="flex justify-between gap-2 text-sm">
              <span className="min-w-0 break-words">{item.label}
                <span className="ml-2 text-xs text-foreground-500">{relationKinds[item.kind]}</span>
              </span>
              <span className="font-mono tabular-nums">{count(item.count)}</span>
            </div>
            <div className="mt-1.5 h-1.5 rounded bg-background-200" aria-hidden="true">
              <div className="h-full rounded bg-primary-500" style={{ width: item.count / max * 100 + "%" }} />
            </div>
          </div>
        )) : <p className="text-sm text-foreground-500">{pick(
          "当前数据集没有导入关系、群组或事件记录。", "This dataset contains no imported relations, groups or events.",
        )}</p>}
      </Card>
      <Card title={pick("授信报告指标覆盖", "Credit report indicator coverage")} icon="ri-bar-chart-line"
        subtitle={pick(
          "每条企业观测计一次。均值仅使用可计算观测，金额类只显示覆盖率。",
          "Each observation is counted once. Means use computable rows; monetary indicators show coverage only.",
        )} bodyClassName="overflow-x-auto p-4">
        <table className="w-full min-w-[30rem] text-left text-sm">
          <thead><tr>{[
            pick("指标 / 计算口径", "Indicator / formula"), pick("可计算", "Available"),
            pick("覆盖率", "Coverage"), pick("均值", "Mean"),
          ].map(label => <th key={label} scope="col" className="border-b border-background-200 px-2 py-2">{label}</th>)}</tr></thead>
          <tbody>{data.indicators.map(indicator => {
            const coverage = data.observationCount ? indicator.available / data.observationCount : 0;
            const value = indicator.mean == null ? "—" : indicator.unit === "%"
              ? (indicator.mean * 100).toFixed(2) + "%" : indicator.mean.toFixed(2) + " " + indicator.unit;
            return <tr key={indicator.id} id={"indicator-" + indicator.id}
              className="scroll-mt-20 border-b border-background-200/60 target:bg-primary-500/10">
              <th scope="row" className="px-2 py-3 font-medium">{indicator.name}
                <span className="mt-1 block text-xs font-normal text-foreground-500">{indicator.formula}</span>
              </th>
              <td className="px-2 py-3 tabular-nums">{count(indicator.available)}</td>
              <td className="px-2 py-3 tabular-nums">{(coverage * 100).toFixed(1)}%</td>
              <td className="px-2 py-3 tabular-nums">{value}</td>
            </tr>;
          })}</tbody>
        </table>
      </Card>
    </div>
    <div className="flex flex-wrap gap-4 text-sm text-primary-500">
      <Link to={"/search?source=uploaded&dataset=" + encodeURIComponent(datasetId)}>
        {pick("查看本数据集的企业与局部图谱", "Browse companies and local graphs")}
      </Link>
      <Link to="/chat">{pick("打开助手生成企业报告", "Open assistant to generate a report")}</Link>
    </div>
  </div>;
}

export default function KnowledgePage() {
  const source = useEnterpriseSource();
  const { pick } = useLang();
  const current = source.selected ?? source.sources.find(item => item.importStatus === "ready");
  return <div className="space-y-5 p-4 md:p-6">
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold">{pick("知识图谱与指标", "Knowledge graph and indicators")}</h1>
        <p className="mt-1 text-sm text-foreground-500">{pick("查看一份数据集整体有哪些关系，以及授信报告能算出哪些指标。", "Inspect dataset-wide relations and credit report indicator coverage.")}</p>
      </div>
      {source.sources.length > 0 && <label className="flex items-center gap-2 text-sm">
        {pick("数据集", "Dataset")}
        <select value={current?.id ?? ""} onChange={event => source.select(event.target.value)}
          className="max-w-64 rounded-md border border-background-300 bg-background-100 p-2">
          {!current && <option value="">{pick("选择数据集", "Choose a dataset")}</option>}
          {source.sources.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>}
    </header>
    {source.loading ? <p role="status">{pick("正在读取数据集…", "Loading datasets…")}</p>
      : source.error ? <p role="alert">{source.error} <button type="button" onClick={source.retry}>{pick("重试", "Retry")}</button></p>
      : current?.importStatus === "ready" ? <DatasetKnowledge key={current.id} datasetId={current.id} />
      : <Card bodyClassName="space-y-2 p-5">
        <p>{pick("请选择一份已完成企业导入的数据集。", "Choose a dataset with a completed enterprise import.")}</p>
        <Link className="text-primary-500" to="/modeling/datasets">{pick("打开数据集工作台", "Open dataset workbench")}</Link>
      </Card>}
    {source.total > source.sources.length && <button type="button" className="text-sm text-primary-500"
      onClick={source.loadMore}>{pick("加载更多数据集", "Load more datasets")}</button>}
  </div>;
}
