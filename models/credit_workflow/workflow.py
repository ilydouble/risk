"""Train and run local credit models on timestamped indicator tables."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

import joblib
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import average_precision_score, brier_score_loss, mean_absolute_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

Task = Literal["risk", "indicator", "historical-amount"]
OBSERVATION_KEY = ["company_id", "as_of"]


def feature_matrix(data: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    missing = set(features) - set(data)
    if missing:
        raise ValueError("缺少指标列 " + "、".join(sorted(missing)))
    matrix = data[features].apply(pd.to_numeric, errors="raise")
    return matrix.replace([np.inf, -np.inf], np.nan)


def train(
    data: pd.DataFrame, *, task: Task, features: list[str], label: str,
    cutoff: str, target: str, currency: str | None,
) -> tuple[dict, dict]:
    reserved = {"company_id", "as_of", "label_known_at", label}
    if not features or len(set(features)) != len(features) or reserved.intersection(features):
        raise ValueError("指标列须明确、唯一，并排除企业标识、时间和结果标签")
    if not target.strip() or (task == "historical-amount" and not currency):
        raise ValueError("须填写预测目标，历史额度任务还须填写统一币种")
    observations = pd.to_datetime(data["as_of"], format="ISO8601", utc=True)
    labels_known = pd.to_datetime(data["label_known_at"], format="ISO8601", utc=True)
    boundary = pd.to_datetime(cutoff, format="ISO8601", utc=True)
    if pd.isna(boundary) or observations.isna().any():
        raise ValueError("观测日期和切分日期须为有效 ISO 日期")
    companies = data["company_id"]
    if companies.isna().any() or data.duplicated(["company_id", "as_of"]).any():
        raise ValueError("企业标识须存在，每企业每个观测日须唯一")
    labels = pd.to_numeric(data[label], errors="raise")
    if (labels.notna() & (labels_known.isna() | (labels_known < observations))).any():
        raise ValueError("有标签的记录须具备有效的标签可获知日期")
    known = labels.notna()
    fitting = known & (observations < boundary) & (labels_known <= boundary)
    evaluation = known & (observations >= boundary)
    if not fitting.any() or not evaluation.any():
        raise ValueError("切分后训练集与留出集均须有可用标签")
    matrix = feature_matrix(data, features)
    if matrix.loc[fitting].isna().all().any():
        raise ValueError("训练集中至少一个指标列全缺失，请删除该列再训练")
    y_train, y_test = labels.loc[fitting], labels.loc[evaluation]
    if not np.isfinite(labels.loc[known].to_numpy()).all():
        raise ValueError("标签须为有限数值")
    if task == "risk":
        if set(y_train) != {0, 1} or not set(y_test) <= {0, 1}:
            raise ValueError("风险标签取 0 或 1，训练期须同时有两类样本")
        estimator = LogisticRegression(max_iter=1000)
    else:
        if task == "historical-amount" and (labels.loc[known] < 0).any():
            raise ValueError("历史额度须为非负金额")
        estimator = Ridge()
    model = make_pipeline(SimpleImputer(strategy="median", add_indicator=True),
                          StandardScaler(), estimator)
    model.fit(matrix.loc[fitting], y_train)
    test_features = matrix.loc[evaluation]
    if task == "risk":
        scores = model.predict_proba(test_features)[:, 1]
        metrics = {"brier": brier_score_loss(y_test, scores)}
        if y_test.nunique() > 1:
            metrics["average_precision"] = average_precision_score(y_test, scores)
    else:
        scores = model.predict(test_features)
        if task == "historical-amount":
            scores = scores.clip(0)
        metrics = {"mae": mean_absolute_error(y_test, scores)}
    metadata = {
        "version": 1, "task": task, "target": target, "features": features,
        "trainingCutoff": cutoff, "currency": currency, "metrics": metrics,
        "trainCount": int(fitting.sum()), "holdoutCount": int(evaluation.sum()),
        "sameCompanyAcrossPeriods": len(set(companies.loc[fitting]) &
                                       set(companies.loc[evaluation])),
    }
    return {"metadata": metadata, "model": model}, metadata


def predict(artifact: dict, data: pd.DataFrame) -> pd.DataFrame:
    metadata, model = artifact["metadata"], artifact["model"]
    matrix = feature_matrix(data, metadata["features"])
    available = matrix.notna().any(axis=1)
    output = data[OBSERVATION_KEY].copy()
    output["target"] = metadata["target"]
    output["currency"] = metadata["currency"]
    output["model_training_cutoff"] = metadata["trainingCutoff"]
    output["score"] = np.nan
    output["status"] = np.where(available, "computed", "no_observed_features")
    if available.any():
        features = matrix.loc[available]
        result = (model.predict_proba(features)[:, 1] if metadata["task"] == "risk"
                  else model.predict(features))
        if metadata["task"] == "historical-amount":
            result = result.clip(0)
        output.loc[available, "score"] = result
    return output


def assemble(
    indicators: pd.DataFrame, predictions: dict[str, pd.DataFrame],
) -> pd.DataFrame:
    """Join dated predictions to existing observations without turning gaps into zeroes."""
    if indicators[OBSERVATION_KEY].isna().any().any():
        raise ValueError("指标表需要完整的企业编号和观测日期")
    if indicators.duplicated(OBSERVATION_KEY).any():
        raise ValueError("指标表的企业编号和观测日期组合须唯一")
    combined = indicators.copy()
    for name, scores in predictions.items():
        if not name.isascii() or not name.isidentifier():
            raise ValueError("预测指标别名须使用英文字母、数字或下划线")
        fields = ["score", "status", "target", "currency", "model_sha256", "model_training_cutoff"]
        if scores[OBSERVATION_KEY].isna().any().any():
            raise ValueError("预测结果须提供完整的企业编号和观测日期")
        observed = pd.to_datetime(scores["as_of"], format="ISO8601", utc=True)
        cutoff = pd.to_datetime(scores["model_training_cutoff"], format="ISO8601", utc=True)
        computed = scores["status"] == "computed"
        if (computed & (observed.isna() | cutoff.isna() | (cutoff > observed))).any():
            raise ValueError("预测用了观测日之后训练的模型，请使用按时间留出的预测")
        prefixed = {field: f"pred_{name}_{field}" for field in fields}
        if set(prefixed.values()).intersection(combined.columns):
            raise ValueError("预测指标列与已有列重名")
        combined = combined.merge(
            scores[OBSERVATION_KEY + fields].rename(columns=prefixed).assign(
                **{prefixed["score"]: scores["score"].where(computed)}
            ),
            on=OBSERVATION_KEY, how="left", validate="one_to_one",
        )
    return combined


def derive_indicators(data: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    # The checkout's backend source is also mounted when running this command offline.
    from risk_api.modules.credit_indicators.calculation import INPUT_FIELDS, calculate

    if set(mapping) - INPUT_FIELDS or set(mapping.values()) - set(data):
        raise ValueError("字段映射须从指标输入名指向原表已有列")
    records = []
    for row in data.to_dict(orient="records"):
        values = {name: row[column] for name, column in mapping.items()}
        measured = calculate(values, {name: name for name in values})
        records.append({
            "company_id": row["company_id"], "as_of": row["as_of"],
            **{name: item.value for name, item in measured.items()},
            "missing_reasons": json.dumps({
                name: item.reasons for name, item in measured.items() if item.value is None
            }, ensure_ascii=False),
        })
    return pd.DataFrame.from_records(records)


def save_artifact(artifact: dict, path: Path) -> None:
    with NamedTemporaryFile(dir=path.parent, suffix=".joblib", delete=False) as temporary:
        staged = Path(temporary.name)
    try:
        joblib.dump(artifact, staged)
        # A concurrent training run cannot silently overwrite an existing artifact.
        os.link(staged, path)
    finally:
        staged.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    fit = commands.add_parser("train")
    fit.add_argument("--task", choices=("risk", "indicator", "historical-amount"), required=True)
    fit.add_argument("--features", nargs="+", required=True)
    fit.add_argument("--label", required=True)
    fit.add_argument("--cutoff", required=True)
    fit.add_argument("--target", required=True)
    fit.add_argument("--currency")
    score = commands.add_parser("predict")
    score.add_argument("--output", type=Path, required=True)
    indicators = commands.add_parser("indicators")
    indicators.add_argument("--input", type=Path, required=True)
    indicators.add_argument("--mapping", type=Path, required=True)
    indicators.add_argument("--output", type=Path, required=True)
    join = commands.add_parser("assemble")
    join.add_argument("--input", type=Path, required=True)
    join.add_argument("--prediction", action="append", required=True, metavar="NAME=CSV")
    join.add_argument("--output", type=Path, required=True)
    for command in (fit, score):
        command.add_argument("--input", type=Path, required=True)
        command.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    try:
        data = pd.read_csv(args.input, dtype={"company_id": "string"})
        if args.command == "indicators":
            mapping = json.loads(args.mapping.read_text(encoding="utf-8"))
            derive_indicators(data, mapping).to_csv(args.output, index=False, mode="x")
        elif args.command == "assemble":
            predictions: dict[str, pd.DataFrame] = {}
            for argument in args.prediction:
                name, separator, filename = argument.partition("=")
                if not separator or not filename or name in predictions:
                    raise ValueError("请使用唯一的 NAME=CSV 指定每份预测结果")
                predictions[name] = pd.read_csv(filename, dtype={"company_id": "string"})
            assemble(data, predictions).to_csv(args.output, index=False, mode="x")
        elif args.command == "train":
            artifact, metadata = train(
                data, task=args.task, features=args.features, label=args.label,
                cutoff=args.cutoff, target=args.target, currency=args.currency,
            )
            save_artifact(artifact, args.model)
            print(json.dumps(metadata, ensure_ascii=False, indent=2))
        else:
            # The operator supplies a trusted artifact from the local training workflow.
            result = predict(joblib.load(args.model), data)
            with args.model.open("rb") as model_file:
                result["model_sha256"] = hashlib.file_digest(model_file, "sha256").hexdigest()
            result.to_csv(args.output, index=False, mode="x")
    except (ValueError, KeyError, OSError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
