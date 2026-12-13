import { useEffect, useState } from "react";
import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";
import { requestEnterpriseOverview } from "@/entities/modeling/api/modelingApi";
import { displayEnterpriseValue } from "@/entities/modeling/lib/enterpriseDisplay";
import type { ResponseEnterpriseOverview, ResponseGetDatasetKnowledge } from "@/shared/api/generated/schema";
import { useLang } from "@/shared/lib/useLang";
import Card from "@/shared/ui/Card";

export default function BusinessIndicatorHierarchy({ data }: { data: ResponseGetDatasetKnowledge }) {
  const { pick } = useLang();
  const [overview, setOverview] = useState<ResponseEnterpriseOverview>();
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => {
    let active = true;
    requestEnterpriseOverview({ datasetId: data.datasetId }).then(result => {
      if (active) setOverview(result);
    }).catch(() => {
      if (active) setUnavailable(true);
    });
    return () => { active = false; };
  }, [data.datasetId]);

  const groups = [
    {
      title: pick("财务与偿债", "Financials and repayment"),
      source: pick("财报、现金流、债务到期表", "Statements, cash flow and debt schedule"),
      fields: ["revenue_growth", "operating_margin", "debt_to_assets", "current_ratio",
        "cash_ratio", "operating_cash_flow_ratio"],
      forecast: pick("未来可偿债现金流；财务指标也可输入风险模型",
        "Forecast cash available for repayment; financial indicators also feed risk models"),
      decision: pick("确定偿债能力上限", "Determine repayment capacity limit"),
      edges: [
        pick("按报表口径计算", "Apply statement formulas"),
        pick("结合逐期流水和债务", "Add cash-flow and debt schedules"),
        pick("按期限利率倒推", "Solve for principal"),
      ],
    },
    {
      title: pick("履约与关联风险", "Payment and connected risk"),
      source: pick("逾期事件、股权、交易与担保关系", "Arrears events, ownership, trade and guarantees"),
      fields: ["arrears_rate", "neighbor_adverse_rate", "neighbor_coverage"],
      forecast: pick("预测未来违约或破产，可用多模型投票", "Predict default or insolvency with model voting"),
      decision: pick("支持准入、复核和风险限额", "Inform eligibility, review and risk limits"),
      edges: [
        pick("统计事件和邻居", "Count events and neighbors"),
        pick("输入风险模型投票", "Feed risk-model voting"),
        pick("按等级匹配政策", "Apply policy by risk tier"),
      ],
    },
    {
      title: pick("资金周转与贷款需求", "Working capital and funding need"),
      source: pick("应收、存货、应付、销售成本与已有融资",
        "Receivables, inventory, payables, cost of sales and existing funding"),
      fields: ["receivable_days", "advance_receipt_days", "inventory_days", "payable_days",
        "prepayment_days", "net_turnover_days", "working_capital_need", "funding_gap"],
      forecast: pick("可采用有依据的预计销售增速", "May use a documented sales growth forecast"),
      decision: pick("确定新增需求上限", "Determine incremental funding limit"),
      edges: [
        pick("由余额算周转天数", "Derive turnover days"),
        pick("估算营运资金，扣已有融资", "Estimate need less financing"),
        pick("与申请金额取低", "Cap at request amount"),
      ],
    },
    {
      title: pick("集团与增信", "Group exposure and guarantees"),
      source: pick("实际控制、贷款合同、担保和抵押物",
        "Control, loan contracts, guarantees and collateral"),
      fields: [],
      extra: pick("集团剩余额度、担保占用、抵押净值", "Group headroom, guarantee exposure and collateral value"),
      forecast: pick("核对当前敞口和权属，可按规则汇总", "Verify current exposure and ownership, then apply policy"),
      decision: pick("确定政策上限和增信条件", "Determine policy limit and security conditions"),
      edges: [
        pick("按集团和合同汇总", "Aggregate group contracts"),
        pick("核对占用及权属", "Verify exposure and title"),
        pick("按同口径扣减", "Subtract on matching terms"),
      ],
    },
    {
      title: pick("行业与国别", "Industry and country"),
      source: pick("行业分类、交易国家、外部评级", "Industry codes, trading countries and external ratings"),
      fields: [],
      extra: pick("行业历史不良率、国别评级和集中度", "Historical industry events, country ratings and concentration"),
      forecast: pick("作为风险模型输入或压力情景参数", "Inputs to risk models or stress scenarios"),
      decision: pick("调整复核条件或政策风险限额", "Adjust review conditions or policy limits"),
      edges: [
        pick("匹配行业和国别", "Match industry and country"),
        pick("输入模型或压力情景", "Feed model or stress scenario"),
        pick("匹配政策条件", "Apply policy conditions"),
      ],
    },
  ];
  const lookup = new Map(data.indicators.map(indicator => [indicator.id, indicator]));
  const datasetModels = overview?.models ?? [];
  const columns = [
    pick("原始数据", "Source data"),
    pick("可计算的指标", "Calculated indicators"),
    pick("预测或上限计算", "Forecast or limit calculation"),
    pick("进入授信决策", "Use in credit decisions"),
  ];
  const layerStyles = [
    "border-sky-500/45 bg-sky-500/10 text-sky-700 dark:text-sky-300",
    "border-teal-500/45 bg-teal-500/10 text-teal-700 dark:text-teal-300",
    "border-amber-500/45 bg-amber-500/10 text-amber-800 dark:text-amber-300",
    "border-violet-500/45 bg-violet-500/10 text-violet-700 dark:text-violet-300",
  ];
  const grid = "grid grid-cols-[minmax(8rem,1fr)_5.5rem_minmax(11rem,1.25fr)_5.5rem_minmax(9rem,1fr)_5.5rem_minmax(8rem,1fr)]";
  return <Card title={pick("授信报告的业务指标图谱", "Business indicator graph for credit reports")}
    icon="ri-flow-chart"
    subtitle={pick("从财报和图关系得到指标，再用于风险预测或额度规则。", "From statements and graph relationships to indicators, forecasts and credit decisions.")}
    bodyClassName="space-y-4 p-4">
    <div className="overflow-x-auto pb-2" tabIndex={0}
      aria-label={pick("业务指标分层图，可横向滚动", "Business indicator graph, scroll horizontally")}>
      <div className="min-w-[55rem] space-y-4">
        <div className={grid}>
          {columns.map((column, index) => <div key={column}
            style={{ gridColumn: index * 2 + 1 }}
            className={"rounded-md border px-3 py-1.5 text-sm font-semibold " + layerStyles[index]}>
            {column}
          </div>)}
        </div>
        {groups.map(group => <section key={group.title} aria-label={group.title}
          className="rounded-lg border border-background-200 p-3">
          <h4 className="mb-2 text-sm font-semibold">{group.title}</h4>
          <div className={grid}>
            {[
              <span>{group.source}</span>,
              <div>
            {group.fields.length > 0
              ? <ul className="space-y-1">{group.fields.map(id => {
                  const indicator = lookup.get(id);
                  if (!indicator) return null;
                  const coverage = data.observationCount ? indicator.available / data.observationCount : 0;
                  return <li key={id}>
                    <details>
                      <summary className="cursor-pointer rounded font-medium focus-visible:outline-2">
                        {indicator.name}
                        <span className="ml-1.5 text-xs font-normal tabular-nums text-foreground-500">
                          {indicator.available > 0 ? (coverage * 100).toFixed(1) + "%"
                            : pick("暂无可计算观测", "No computable observations")}
                        </span>
                      </summary>
                      <div className="space-y-1 pt-1 text-xs text-foreground-600">
                        <p>{indicator.formula}</p>
                        <a href={"#indicator-" + id} className="text-primary-500 underline">
                          {pick("查看统计", "View coverage")}
                        </a>
                      </div>
                    </details>
                  </li>;
                })}</ul>
              : <div>{group.extra}<p className="text-xs text-foreground-500">
                  {pick("需专项数据，当前未汇总", "Requires separate inputs; not aggregated here")}
                </p></div>}
              </div>,
              <span>{group.forecast}</span>,
              <span className="font-semibold">{group.decision}</span>,
            ].map((content, index) => <div key={columns[index]} className="contents">
              <div className={"flex min-h-20 items-center rounded-lg border p-2.5 text-sm leading-5 " + layerStyles[index]}>
                {content}
              </div>
              {index < group.edges.length && <div
                className="flex flex-col items-center justify-center gap-0.5 px-1 text-center text-[11px] leading-4 text-foreground-600">
                <span>{group.edges[index]}</span>
                <span className="flex w-full items-center text-foreground-500" aria-hidden="true">
                  <span className="ml-0.5 h-px flex-1 bg-current" /><ArrowRight size={12} className="-ml-1 shrink-0" />
                </span>
              </div>}
            </div>)}
          </div>
        </section>)}
      </div>
    </div>
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-violet-500/45 bg-violet-500/10 p-3 text-sm">
      <span>{pick("需求上限 · 偿债上限 · 政策上限", "Funding · repayment · policy caps")}</span>
      <span className="flex items-center gap-1 text-xs text-foreground-600">
        {pick("资料齐备且通过准入后取最低值", "Take the lowest once eligible and inputs are complete")}
        <ArrowRight aria-hidden="true" size={14} />
      </span>
      <strong className="text-violet-700 dark:text-violet-300">{pick("建议新增额度", "Recommended increase")}</strong>
    </div>
    <div className="rounded-md border border-background-200 p-3">
      <h4 className="font-medium">{pick("本数据集的模型输出", "Model outputs for this dataset")}</h4>
      {unavailable ? <p className="mt-1 text-sm text-foreground-500">{pick("暂时无法读取模型记录。", "Could not load model records.")}</p>
        : !overview ? <p role="status" className="mt-1 text-sm text-foreground-500">{pick("正在读取模型记录…", "Loading model records…")}</p>
        : datasetModels.length ? <>
          <p className="mt-1 text-sm text-foreground-500">{pick("预测目标", "Prediction target")} · {displayEnterpriseValue(overview.target)}</p>
          <ul className="mt-2 flex flex-wrap gap-2">
            {datasetModels.map(model => <li key={model.id} className="rounded border border-background-200 px-2 py-1 text-sm">
              <Link to={"/modeling/models?model=" + encodeURIComponent(model.id)} className="text-primary-500">{model.name}</Link>
              <span className="ml-2 text-xs text-foreground-500">{pick(
                "已预测 " + model.predictionCount.toLocaleString() + " 条",
                model.predictionCount.toLocaleString() + " predictions",
              )}</span>
            </li>)}
          </ul>
        </> : <p className="mt-1 text-sm text-foreground-500">{pick("当前数据集暂无登记模型。", "No models are registered for this dataset.")}</p>}
    </div>
  </Card>;
}
