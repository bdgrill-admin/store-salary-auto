"""
분당그릴 실시간 마케팅 경영 스냅샷 조회 스크립트
(매출 추이, 목표 회복 갭, 부위별 최신 원가율·마진 순위, 진행 중 캠페인 요약 출력)
"""

import os
import sys
import json

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import toml
import gspread
from settlement_utils import clean_int, normalize_ym

MASTER_DB_ID = "1-PcmKzW2NCU2AQinTE6Hz8LwXuO-8-X3yux2_C7VKw8"
TARGET_MONTHLY_SALES = 55_000_000


def main():
    os.chdir(ROOT_DIR)
    sec_path = os.path.join(ROOT_DIR, ".streamlit", "secrets.toml")
    secrets = toml.load(sec_path) if os.path.exists(sec_path) else {}
    sales_id = secrets.get("SALES_SHEET_BUNDANG", "")

    gc = gspread.service_account(os.path.join(ROOT_DIR, "credentials.json"))
    db_ss = gc.open_by_key(MASTER_DB_ID)
    titles = [w.title.strip() for w in db_ss.worksheets()]

    # 1. 최신 고기 원가 및 판매가 마진 계산
    meat_cost_map = {}
    latest_meat_ym = ""
    if "월말정산_고기원가" in titles:
        m_rows = db_ss.worksheet("월말정산_고기원가").get_all_values()
        if len(m_rows) >= 2:
            ym_set = sorted({normalize_ym(r[0]) for r in m_rows[1:] if len(r) >= 3 and clean_int(r[2]) > 0})
            if ym_set:
                latest_meat_ym = ym_set[-1]
                for r in m_rows[1:]:
                    if len(r) >= 3 and normalize_ym(r[0]) == latest_meat_ym and clean_int(r[2]) > 0:
                        meat_cost_map[r[1].strip()] = clean_int(r[2])

    margin_items = []
    if "메뉴_판매가이력" in titles:
        menu_rows = db_ss.worksheet("메뉴_판매가이력").get_all_values()
        if len(menu_rows) >= 2:
            headers = [h.strip() for h in menu_rows[0]]
            for r in menu_rows[1:]:
                d = {headers[i]: (r[i].strip() if i < len(r) else "") for i in range(len(headers)) if headers[i]}
                if d.get("현재적용", "").upper() == "TRUE" and d.get("카테고리") == "구이":
                    part = d.get("매칭부위", "").strip()
                    wt = clean_int(d.get("제공중량(g)", 180)) or 180
                    price = clean_int(d.get("판매가", 0))
                    kg_cost = meat_cost_map.get(part, 0)
                    if price > 0 and kg_cost > 0:
                        unit_cost = int(round(kg_cost * (wt / 1000.0)))
                        cost_ratio = round((unit_cost / price) * 100, 1)
                        margin_items.append({
                            "메뉴명": d.get("메뉴명"),
                            "부위": part,
                            "판매가": price,
                            "1인분원가": unit_cost,
                            "원가율(%)": cost_ratio,
                            "1인분마진": price - unit_cost,
                        })
    margin_items.sort(key=lambda x: x["원가율(%)"])

    # 2. 최근 월별 매출 추이
    recent_sales = []
    if sales_id:
        s_ss = gc.open_by_key(sales_id)
        s_rows = s_ss.worksheet("월별매출").get_all_values()
        sales_by_ym = {}
        for r in s_rows[1:]:
            if len(r) >= 2 and r[0].strip():
                ym = normalize_ym(r[0].strip())
                val = clean_int(r[1])
                if ym and val > 0:
                    sales_by_ym[ym] = val
        for ym in sorted(sales_by_ym.keys())[-6:]:
            recent_sales.append({"정산월": ym, "총매출": sales_by_ym[ym]})

    # 3. 등록된 마케팅 캠페인
    campaigns = []
    if "마케팅_캠페인" in titles:
        c_rows = db_ss.worksheet("마케팅_캠페인").get_all_values()
        if len(c_rows) >= 2:
            c_hdr = [h.strip() for h in c_rows[0]]
            for r in c_rows[1:][-5:]:
                campaigns.append({c_hdr[i]: (r[i] if i < len(r) else "") for i in range(len(c_hdr)) if c_hdr[i]})

    snapshot = {
        "target_monthly_sales": TARGET_MONTHLY_SALES,
        "latest_meat_cost_ym": latest_meat_ym,
        "best_margin_meats": margin_items,
        "recent_6m_sales": recent_sales,
        "recent_campaigns": campaigns,
    }
    print(json.dumps(snapshot, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
