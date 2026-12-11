"""Specification constants for the inventory disposal plan."""
from __future__ import annotations

ARTIFACT_KIND = "库存处置建议单"
MODEL_TASK = "结合库龄和业务约束选择清仓调拨停采待确认处置"
DIFFERENCE = "呆滞库存处置"

ACT_CLEAR = "CLEAR"
ACT_TRANSFER = "TRANSFER"
ACT_STOP = "STOP"
ACT_PENDING = "PENDING"
ACT_KEEP = "KEEP"
ACTIONS = (ACT_CLEAR, ACT_TRANSFER, ACT_STOP, ACT_PENDING)
ACTION_PREFIX = {
    ACT_CLEAR: "CL",
    ACT_TRANSFER: "TR",
    ACT_STOP: "SP",
    ACT_PENDING: "PD",
}
ACTION_LABELS = {
    ACT_CLEAR: "清仓",
    ACT_TRANSFER: "调拨",
    ACT_STOP: "停采",
    ACT_PENDING: "待确认",
    ACT_KEEP: "不处置",
}
ACTION_HINTS = {
    ACT_CLEAR: "折价清仓并停止补货",
    ACT_TRANSFER: "调拨至有需求的兄弟仓",
    ACT_STOP: "停采并等现有库存消化",
    ACT_PENDING: "等质量或业务负责人判定",
}

PART_AGE = "AGE_PART"
PART_VALUE = "VALUE_PART"
PART_COVER = "COVER_PART"
PART_CONSTRAINT = "CONSTRAINT_PART"
PART_ORDER = (PART_AGE, PART_VALUE, PART_COVER, PART_CONSTRAINT)
PART_LABELS = {
    PART_AGE: "库龄证据",
    PART_VALUE: "资金占用证据",
    PART_COVER: "需求覆盖证据",
    PART_CONSTRAINT: "业务约束证据",
}
PART_MAX = {
    PART_AGE: 40.0,
    PART_VALUE: 30.0,
    PART_COVER: 20.0,
    PART_CONSTRAINT: 10.0,
}

AGING_BUCKETS = (
    (30, 0.2, "新鲜"),
    (90, 0.4, "正常"),
    (180, 0.65, "偏呆"),
    (365, 0.85, "呆滞"),
    (10**9, 1.0, "死滞"),
)

TARGET_MONTHS = 4.0
STOP_MONTHS = 6.0
CLEAR_MONTHS = 18.0
CLEAR_AGE_DAYS = 365
CLEAR_SHELF_LIFE_DAYS = 45
CRITICAL_SHELF_LIFE_DAYS = 30
TRANSFER_DEMAND_RATIO = 0.4
TRANSFER_SAVING_RATE = 0.12
CAPACITY_PRESSURE = 0.85

CONSTRAINT_WEIGHT = {
    "quality_hold": 0.6,
    "custom_only": 0.5,
    "near_expiry": 0.6,
    "seasonal_closed": 0.3,
    "capacity_pressure": 0.4,
}
CONSTRAINT_LABELS = {
    "quality_hold": "质检冻结",
    "custom_only": "定制专用",
    "near_expiry": "临近保质",
    "seasonal_closed": "过季",
    "capacity_pressure": "仓容紧张",
}

BLOCK_SCORE = 60.0
CANDIDATE_MIN_SCORE = 5.0
SELECT_MIN = 5
SELECT_MAX = 6

RULES = (
    {
        "code": "R-AGE-01",
        "text": "库龄按 30/90/180/365 天分桶，桶位系数乘上限 40 分得到库龄证据得分",
        "blocking": False,
    },
    {
        "code": "R-CLEAR-01",
        "text": "剩余保质 ≤45 天、库龄 ≥365 天或库存覆盖 ≥18 个月的 SKU 处置动作锁定清仓",
        "blocking": True,
    },
    {
        "code": "R-TRANSFER-01",
        "text": "调拨仅在目标仓月需求 ≥ 富余量 40% 且调拨净收益为正时成立，否则退回停采",
        "blocking": False,
    },
    {
        "code": "R-PRIORITY-01",
        "text": "执行顺序按得分降序；剩余保质 ≤30 天的清仓项不因总分低而跳过",
        "blocking": True,
    },
)

CHECK_IDS = (
    "G1-1",
    "G1-2",
    "G1-3",
    "G1-4",
    "G1-5",
    "G2-1",
    "G2-2",
    "G2-3",
    "G2-4",
    "G3-1",
    "G3-2",
    "G3-3",
    "G3-4",
    "G4-1",
    "G4-2",
    "G5-1",
    "G6-1",
    "G6-2",
    "G7-1",
    "G7-2",
)
CHECK_LABELS = {
    "G1-1": "summary 长度 180-480",
    "G1-2": "findings 数量 4-6、字段集完整、item_id 唯一",
    "G1-3": "recommendation 长度 25-110",
    "G1-4": "execution 长度 12-140",
    "G1-5": "composition 四段、part_key 顺序、label 照抄、explanation 40-120",
    "G2-1": "选中 item_id 全部来自程序候选集",
    "G2-2": "全部优先执行项必须被选中",
    "G2-3": "action_code 与程序处置动作一致",
    "G2-4": "value_text 照抄程序口径值",
    "G3-1": "summary 含呆滞 SKU 数与占用资金",
    "G3-2": "summary 含账面占比与仓数",
    "G3-3": "summary 含清仓项数、候选条数与优先条数",
    "G3-4": "每条 recommendation 含得分、占比与信号三个锚点",
    "G4-1": "evidence 为库存台账原文片段且可回溯、10-100 字",
    "G4-2": "note 含 item_id 且 22-110 字",
    "G5-1": "全文无责任判定与清空承诺",
    "G6-1": "execution 含处置动作词与数字；checks 2-4 条、risks 2-3 条长度合规",
    "G6-2": "执行顺序优先项在前，首位为得分最高的优先项",
    "G7-1": "全文数字在白名单内（防编造）",
    "G7-2": "composition 的 part_key 与 score_text 照抄程序",
}
GATE_CHECKS = len(CHECK_IDS)

OUTPUT_KEYS = ("summary", "findings", "composition", "checks", "risks")
FINDING_KEYS = (
    "item_id",
    "action_code",
    "recommendation",
    "value_text",
    "execution",
    "evidence",
    "note",
)
COMPOSITION_KEYS = ("part_key", "label", "explanation", "score_text")

ACTION_WORDS = (
    "清点",
    "复核",
    "调拨",
    "清仓",
    "折价",
    "促销",
    "停采",
    "冻结",
    "复检",
    "对账",
    "通知",
    "排期",
    "锁定",
    "移库",
    "盘点",
)

FORBIDDEN_PHRASES = (
    "直接报废",
    "强制清退",
    "全部销毁",
    "责任到人",
    "处罚业务员",
    "保证售罄",
    "包销",
    "特批放行",
    "降价即可清空",
    "无需复核",
)

LIMITS = {
    "summary": (180, 480),
    "recommendation": (25, 110),
    "execution": (12, 140),
    "note": (22, 110),
    "evidence": (10, 100),
    "value_text": (8, 80),
    "explanation": (40, 120),
}
COMPOSITION_LIMITS = {"parts": (4, 4), "explanation": (40, 120)}
CHECKS_LIMITS = {"count": (2, 4), "text": (15, 80)}
RISKS_LIMITS = {"count": (2, 3), "text": (20, 100)}
SCHEMA_VERSION = "0.2"
