import copy
import json
from dataclasses import dataclass


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    rows = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"Dòng {number} không phải object JSON")
            rows.append(row)
    # Check every row only after parsing, so one bad split rejects the whole file.
    for row in rows:
        _require_dev(row)
    return rows


def _require_dev(row: dict) -> None:
    if row.get("split") != "dev":
        raise SplitError(f"Trace phải thuộc split dev, gặp {row.get('split')!r} ở {row.get('task_id')!r}")


def _is_test_result(event) -> bool:
    return isinstance(event, dict) and event.get("type") == "test_result"


def _first_tag(row: dict):
    """Tag đầu tiên của lượt trượt: ưu tiên failed_tags của row, sau đó event trượt đầu tiên."""
    tags = row.get("failed_tags") or []
    if tags:
        return tags[0]
    for event in row.get("events") or []:
        if _is_test_result(event) and not event.get("passed") and event.get("failed_tags"):
            return event["failed_tags"][0]
    return None


def _evidence(row: dict, tag: str) -> list[dict]:
    """Event test_result trượt của tác vụ, ưu tiên event có chứa đúng tag của cụm."""
    failing = [event for event in row.get("events") or [] if _is_test_result(event) and event.get("passed") is False]
    matching = [event for event in failing if tag in (event.get("failed_tags") or [])]
    return [{"task_id": row["task_id"], "split": row["split"], "event": copy.deepcopy(event)}
            for event in (matching or failing)]


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if isinstance(min_size, bool) or not isinstance(min_size, int) or min_size < 1:
        raise ValueError("min_size phải là số nguyên >= 1")
    for row in rows:
        _require_dev(row)

    groups: dict[str, dict[str, dict]] = {}
    for row in rows:
        if row.get("passed"):
            continue
        tag = _first_tag(row)
        if not tag or not row.get("family") or not row.get("task_id"):
            continue
        # One entry per task_id: the first failing row in file order wins.
        groups.setdefault(f"{row['family']}:{tag}", {}).setdefault(row["task_id"], row)

    clusters = []
    for key in sorted(groups):
        members = groups[key]
        if len(members) < min_size:
            continue
        tag = key.split(":", 1)[1]
        task_ids = sorted(members)
        evidence, seen = [], set()
        for task_id in task_ids:
            for item in _evidence(members[task_id], tag):
                ident = (item["task_id"], json.dumps(item["event"], sort_keys=True))
                if ident not in seen:
                    seen.add(ident)
                    evidence.append(item)
        if len(evidence) < 2:
            continue
        clusters.append(Cluster(key=key, task_ids=task_ids, evidence=evidence))
    return clusters
