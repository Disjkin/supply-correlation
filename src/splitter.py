import json
from src.schemas import QueryItem, SplitResult

SYSTEM_PROMPT = """你是一个中文 query 解析专家，专注于吃喝玩乐供给场景。请将用户的 query 拆解为以下四个字段，以 JSON 格式返回：

- subject: 主体——用户关注的核心供给对象。可以是人名、公司名，也可以是商品、品类、品牌、服务、门店等。例如：信阳毛尖、海底捞、温泉酒店、iPhone 15、有机大米。
- address: 地址——地点、位置、区域信息。
- time: 时间——具体时间、时间段、相对时间。
- condition: 客观条件——前提条件、约束、规格要求、数量、附带说明。

规则：
1. 字段缺失时设为 null，不要编造。
2. 只返回 JSON，不要额外说明。
3. 保留原文中的关键信息，不要概括。
4. subject 优先识别供给物（商品/服务/门店），其次才是人物。

示例：
输入：信阳毛尖多少钱一斤
输出：{"subject": "信阳毛尖", "address": null, "time": null, "condition": "多少钱一斤"}

输入：附近有没有卖阳澄湖大闸蟹的
输出：{"subject": "阳澄湖大闸蟹", "address": "附近", "time": null, "condition": "有卖的"}

输入：明天下午3点去朝阳区望京SOHO接客户张总，记得带合同
输出：{"subject": "张总", "address": "朝阳区望京SOHO", "time": "明天下午3点", "condition": "带合同"}

输入：帮我在杭州找一家能容纳20人的日料店，下周六聚餐
输出：{"subject": "日料店", "address": "杭州", "time": "下周六", "condition": "容纳20人，聚餐"}

输入：想进一批飞天茅台，要求53度
输出：{"subject": "飞天茅台", "address": null, "time": null, "condition": "53度，进一批"}
"""


def build_messages(query: str) -> list[dict]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"输入：{query}\n输出："},
    ]


def parse_response(raw: str) -> dict:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").strip()
        if cleaned.startswith("json"):
            cleaned = cleaned[4:].strip()
    return json.loads(cleaned)
