"""Unit tests for synced 4-field extraction & canonicalization in policy_contract.py."""

from __future__ import annotations

from app.services.doc_policies.policy_contract import (
    canonicalize_policy_field_value,
    extract_policy_core_checks,
)


def _check_map(checks: list[dict]) -> dict[str, dict]:
    return {c["fieldKey"]: c for c in checks}


def test_pay_intv_years_bnf_and_valid_date_semantic_parity() -> None:
    old_pages = [
        (
            5,
            "\n".join(
                [
                    "保险合同编号：8808128327101488",
                    "投保人：陈一性别：男证件类型：身份证证件号码：110101198001010010",
                    "被保险人：陈小八性别：男证件类型：身份证证件号码：110101202001010036",
                    "身故保险金受益人： 法定受益人",
                ]
            ),
        ),
        (
            6,
            "\n".join(
                [
                    "险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率",
                    "瑞众福临门（少儿3.0版）年金保险（分红型） RMB1345.10 RMB10000.00 被保险人终身 至18周岁 年缴",
                ]
            ),
        ),
        (
            9,
            "\n".join(
                [
                    "12.若您未填写身故保险金受益人信息，我公司将依据《中华人民共和国保险法》相关规定",
                    "姓名：陈一性别： ✓男女出生日期：1980年01月01日证件类型： ✓身份证其他国籍/地区： 中国",
                    "证件号码 110101198001010010 证件有效期限： 2035年05月01日长期",
                    "被保险人是投保人的： 本人配偶父母 ✓子女其他 ★若投保人与被保险人为同一人，则免填此栏。",
                    "被姓名：陈小八性别： ✓男女出生日期：2020年01月01日证件类型： ✓身份证其他国籍/地区： 中国",
                    "保",
                    "险",
                    "人证件号码 110101202001010036 证件有效期限： 2028年11月21日长期",
                ]
            ),
        ),
        (
            10,
            "\n".join(
                [
                    "★法定继承人以外的指定受益人，请填写以下信息： ★若不指定身故受益人，免填此栏。",
                    "姓名： 国籍： 与被保险人关系： 受益顺序： 职业： 证件有效期： 长期",
                    "交费方式： 银行自动转账柜面代收其他",
                ]
            ),
        ),
    ]

    new_pages = [
        (
            5,
            "\n".join(
                [
                    "保险合同编号：8808128327101488",
                    "投保人信息                       被保险人信息",
                    "投保人姓名：陈一                 被保险人姓名：陈小八",
                    "证件有效期：2035-05-01           证件有效期：2023-11-21至2028-11-21",
                    "身故受益人：按法定",
                ]
            ),
        ),
        (
            6,
            "\n".join(
                [
                    "险种名称 基本保险金额 每期保险费 交费年期 保险期间 交费方式",
                    "瑞众福临门（少儿3.0版）年金保险（分红型） RMB1345.10 RMB10000.00 至18周岁 终身 年交",
                ]
            ),
        ),
    ]

    checks, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488",
        old_pages=old_pages,
        new_pages=new_pages,
    )
    by_key = _check_map(checks)

    assert by_key["PayIntv"]["oldPdfValue"] == "年缴"
    assert by_key["PayIntv"]["newPdfValue"] == "年交"
    assert by_key["PayIntv"]["status"] == "MATCH"

    assert by_key["Years"]["oldPdfValue"] == "被保险人终身"
    assert by_key["Years"]["newPdfValue"] == "终身"
    assert by_key["Years"]["status"] == "MATCH"

    assert by_key["BnfNames"]["oldPdfValue"] == "法定受益人"
    assert by_key["BnfNames"]["newPdfValue"] == "按法定"
    assert by_key["BnfNames"]["status"] == "MATCH"

    assert by_key["InsuredIdTypeValidDate"]["oldPdfValue"] == "2028年11月21日"
    assert by_key["InsuredIdTypeValidDate"]["oldPage"] == 9
    assert by_key["InsuredIdTypeValidDate"]["newPdfValue"] == "2028-11-21"
    assert by_key["InsuredIdTypeValidDate"]["status"] == "MATCH"


def test_bnf_table_multi_beneficiary_order_independent_and_canonicalization() -> None:
    old_pages = [
        (
            5,
            "\n".join(
                [
                    "身故受益人",
                    "姓名 性别 证件类型 证件号码 受益顺序 受益比例",
                    "张三 男 身份证 110101199001011234 第一顺序 50%",
                    "李四 女 身份证 110101199202025678 第一顺序 50%",
                ]
            ),
        )
    ]
    new_pages = [
        (
            5,
            "身故保险金受益人：李四、张三",
        )
    ]
    checks, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488",
        old_pages=old_pages,
        new_pages=new_pages,
    )
    by_key = _check_map(checks)
    assert by_key["BnfNames"]["oldPdfValue"] == "张三、李四"
    assert by_key["BnfNames"]["newPdfValue"] == "李四、张三"
    assert by_key["BnfNames"]["status"] == "MATCH"

    assert canonicalize_policy_field_value("PayIntv", "趸缴") == "一次交清"
    assert canonicalize_policy_field_value("Years", "至被保险人年满八十周岁") == "至80周岁"
    assert canonicalize_policy_field_value("InsuredIdTypeValidDate", "3000-01-01") == "长期"
    assert canonicalize_policy_field_value("InsuredIdTypeValidDate", "2024-01-01至长期") == "长期"
    assert canonicalize_policy_field_value("InsuredIdTypeValidDate", "2044年10月21日") == "2044-10-21"
    assert (
        canonicalize_policy_field_value("RiskName", "瑞众福临门(少儿3.0版)年金保险(分红型)")
        == "瑞众福临门（少儿3.0版）年金保险（分红型）"
    )


def test_cover_page_stacked_risk_name_and_spaced_cjk_labels() -> None:
    old_pages = [
        (
            1,
            "\n".join(
                [
                    "保单验真&时空保单",
                    "保险合同编号： 8808128327101488 投保险种",
                    "瑞众福临门（少儿3.0版）年金保险（分红型）",
                    "投 保 人 姓 名 ： 陈一",
                    "被保险人姓名： 陈小八",
                    "瑞众人寿保险有限责任公司签章",
                ]
            ),
        )
    ]
    new_pages = [
        (
            1,
            "\n".join(
                [
                    "保险合同编号： 8808128327101488 投保险种",
                    "投 保 人 姓 名 ： 陈一 瑞众福临门(少儿3.0版)年金保险",
                    "被保险人姓名： 陈小八 (分红型)",
                ]
            ),
        )
    ]
    checks, product_name, applicant_name, _ = extract_policy_core_checks(
        policy_no="8808128327101488",
        old_pages=old_pages,
        new_pages=new_pages,
    )
    by_key = _check_map(checks)
    assert by_key["RiskName"]["oldPdfValue"] == "瑞众福临门（少儿3.0版）年金保险（分红型）"
    assert by_key["RiskName"]["newPdfValue"] == "瑞众福临门(少儿3.0版)年金保险(分红型)"
    assert by_key["RiskName"]["status"] == "MATCH"
    assert by_key["AppntName"]["oldPdfValue"] == "陈一"
    assert by_key["AppntName"]["newPdfValue"] == "陈一"
    assert by_key["AppntName"]["status"] == "MATCH"
    assert product_name == "瑞众福临门(少儿3.0版)年金保险(分红型)"
    assert applicant_name == "陈一"

    # Prose mentioning 投保险种 must not produce a false match
    prose_checks, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488",
        old_pages=[(1, "如果您选择的投保险种为分红保险，红利是不保证的。")],
        new_pages=[(1, "如果您选择的投保险种为分红保险，红利是不保证的。")],
    )
    assert _check_map(prose_checks)["RiskName"]["oldPdfValue"] == ""


def test_grid_box_bank_account_extraction() -> None:
    old_pages = [
        (
            4,
            "\n".join(
                [
                    "E．转账信息",
                    "投保人账户名：陈一 开户银行：中国农业银行",
                    "银行账号 1 2 3 4 9 7 1 1 2 7 4 8 9 3 7 4 5 9 3",
                    "第二部分授权与声明",
                ]
            ),
        )
    ]
    new_pages = [
        (
            4,
            "银行卡号：1234-9711-2748-9374-593",
        )
    ]
    checks, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488",
        old_pages=old_pages,
        new_pages=new_pages,
    )
    by_key = _check_map(checks)
    assert by_key["AppntBankAccNo"]["oldPdfValue"] == "1234971127489374593"
    assert by_key["AppntBankAccNo"]["newPdfValue"] == "1234971127489374593"
    assert by_key["AppntBankAccNo"]["status"] == "MATCH"

    # Masked grid-box with pipe borders
    masked_checks, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488",
        old_pages=[(4, "银行账号 | 6 | 2 | 2 | 8 | * | * | * | * | 4 | 5 | 9 | 3")],
        new_pages=[(4, "银行账号：6228****4593")],
    )
    masked_acc = _check_map(masked_checks)["AppntBankAccNo"]
    assert masked_acc["oldPdfValue"] == "6228****4593"
    assert masked_acc["newPdfValue"] == "6228****4593"
    assert masked_acc["status"] == "MATCH"




def test_cover_page_missing_risk_name_does_not_fallback_and_strips_book_title_marks() -> None:
    old_pages = [
        (
            3,
            "\n".join(
                [
                    "个人保险合同",
                    "保单验真&时空保单",
                    "保险合同编号： 8808128327101488 投保险种",
                    "瑞众福临门（少儿3.0版）年金保险（分红型）",
                    "投保人姓名： 陈一",
                    "被保险人姓名： 陈小八",
                    "瑞众人寿保险有限责任公司签章",
                ]
            ),
        ),
        (
            6,
            "险种名称 基本保险金额 每期保险费 保险期间 交费年期\n"
            "瑞众福临门（少儿3.0版）年金保险（分红型） RMB1345.10 RMB10000.00 终身 至18周岁",
        ),
        (
            28,
            "\n".join(
                [
                    "【利益演示】",
                    "被保险人：小瑞，男，10周岁",
                    "投保产品：《瑞众福临门（少儿3.0版）年金保险（分红型）》",
                    "保单利益演示：采用保证利益演示和红利利益演示两档，详见如下案例。",
                ]
            ),
        ),
    ]
    # New PDF: Page 3 has 投保险种 label but NO product name underneath;
    # later pages still have Page 6 schedule table, Page 7 cash value table, and Page 28 【利益演示】.
    new_pages = [
        (
            3,
            "\n".join(
                [
                    "个人保险合同",
                    "保单验真&时空保单",
                    "保险合同编号： 8808128327101488 投保险种",
                    "投保人姓名： 陈一",
                    "被保险人姓名： 陈小八",
                    "瑞众人寿保险有限责任公司签章",
                ]
            ),
        ),
        (
            6,
            "险种名称 基本保险金额 每期保险费 保险期间 交费年期\n"
            "瑞众福临门（少儿3.0版）年金保险（分红型） RMB1345.10 RMB10000.00 终身 至18周岁",
        ),
        (
            7,
            "保险合同编号：8808128327101488 险种名称：瑞众福临门（少儿3.0版）年金保险（分红型）",
        ),
        (
            28,
            "\n".join(
                [
                    "【利益演示】",
                    "被保险人：小瑞，男，10周岁",
                    "投保产品：《瑞众福临门（少儿3.0版）年金保险（分红型）》",
                    "保单利益演示：采用保证利益演示和红利利益演示两档，详见如下案例。",
                ]
            ),
        ),
    ]

    checks, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488",
        old_pages=old_pages,
        new_pages=new_pages,
    )
    risk = _check_map(checks)["RiskName"]
    assert risk["oldPdfValue"] == "瑞众福临门（少儿3.0版）年金保险（分红型）"
    assert risk["newPdfValue"] == ""
    assert risk["newPage"] == 3
    assert risk["status"] == "NEW_PLATFORM_ERR"

    # Book title marks 《》 must be stripped both in extraction and canonicalization
    assert (
        canonicalize_policy_field_value("RiskName", "《瑞众福临门（少儿3.0版）年金保险（分红型）》")
        == "瑞众福临门（少儿3.0版）年金保险（分红型）"
    )
    book_checks, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488",
        old_pages=[(3, "投保险种：《瑞众福临门（少儿3.0版）年金保险（分红型）》")],
        new_pages=[(3, "投保险种：瑞众福临门（少儿3.0版）年金保险（分红型）")],
    )
    book_risk = _check_map(book_checks)["RiskName"]
    assert book_risk["oldPdfValue"] == "瑞众福临门（少儿3.0版）年金保险（分红型）"
    assert book_risk["newPdfValue"] == "瑞众福临门（少儿3.0版）年金保险（分红型）"
    assert book_risk["status"] == "MATCH"

    # Demo illustration page must never supply RiskName even when no cover page exists
    demo_checks, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488",
        old_pages=[
            (
                28,
                "【利益演示】\n被保险人：小瑞，男，10周岁\n投保产品：《瑞众福临门（少儿3.0版）年金保险（分红型）》",
            )
        ],
        new_pages=[
            (
                6,
                "险种名称 基本保险金额\n瑞众福临门（少儿3.0版）年金保险（分红型） RMB1345.10",
            )
        ],
    )
    assert _check_map(demo_checks)["RiskName"]["oldPdfValue"] == ""
    assert _check_map(demo_checks)["RiskName"]["newPdfValue"] == "瑞众福临门（少儿3.0版）年金保险（分红型）"


def test_risk_name_hardened_layouts_and_wrapped_continuations() -> None:
    # 1. Short wrapped continuation lines ("寿险", "（A款）", unclosed paren "型）")
    wrap_old = [
        (
            3,
            "\n".join(
                [
                    "个人保险合同",
                    "保险合同编号：8808128327101488 投保险种",
                    "投保人姓名：陈一 瑞众传世金生（尊享版）终身",
                    "被保险人姓名：陈小八 寿险",
                    "合同生效日期：2026 年 12 月 02 日 （A款）",
                ]
            ),
        )
    ]
    wrap_new = [
        (
            3,
            "\n".join(
                [
                    "个人保险合同",
                    "投保险种名称：瑞众传世金生（尊享版）终身寿险（A款）",
                ]
            ),
        )
    ]
    checks, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488", old_pages=wrap_old, new_pages=wrap_new
    )
    risk = _check_map(checks)["RiskName"]
    assert risk["oldPdfValue"] == "瑞众传世金生（尊享版）终身寿险（A款）"
    assert risk["newPdfValue"] == "瑞众传世金生（尊享版）终身寿险（A款）"
    assert risk["status"] == "MATCH"

    # 2. Two-column row with 基本保险金额 on left and product name on right + leading 主险：/ 1、
    two_col_old = [
        (
            3,
            "\n".join(
                [
                    "个人保险合同",
                    "保险合同编号：8808128327101488 投保险种（主险）",
                    "基本保险金额：100,000.00元 瑞众南山松（鑫享版）终身寿险",
                ]
            ),
        )
    ]
    two_col_new = [
        (
            3,
            "\n".join(
                [
                    "个人保险合同",
                    "【投保险种】",
                    "1、主险：瑞众南山松（鑫享版）终身寿险。",
                ]
            ),
        )
    ]
    checks2, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488", old_pages=two_col_old, new_pages=two_col_new
    )
    risk2 = _check_map(checks2)["RiskName"]
    assert risk2["oldPdfValue"] == "瑞众南山松（鑫享版）终身寿险"
    assert risk2["newPdfValue"] == "瑞众南山松（鑫享版）终身寿险"
    assert risk2["status"] == "MATCH"

    # 3. TOC page mentioning 个人保险合同 + 投保险种 must NOT trigger Fail-Closed before Page 3
    toc_pages = [
        (2, "合同目录\n个人保险合同\n一、投保险种\n二、保险期间"),
        (
            3,
            "个人保险合同\n投保险种 基本保险金额 每期保险费 保险期间\n"
            "瑞众医保通（普惠版）费用补偿医疗险 100,000.00元 500.00元 1年",
        ),
    ]
    checks3, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488", old_pages=toc_pages, new_pages=toc_pages
    )
    risk3 = _check_map(checks3)["RiskName"]
    assert risk3["oldPdfValue"] == "瑞众医保通（普惠版）费用补偿医疗险"
    assert risk3["oldPage"] == 3
    assert risk3["status"] == "MATCH"

    # 4. Schedule table mid-word wrap ("年金保" + "险（分红型）")
    sched_pages = [
        (
            6,
            "险种名称 每期保险费 保险期间\n"
            "瑞众福临门（少儿3.0版）年金保 RMB10000.00 终身\n"
            "险（分红型）",
        )
    ]
    checks4, _, _, _ = extract_policy_core_checks(
        policy_no="8808128327101488", old_pages=sched_pages, new_pages=sched_pages
    )
    assert _check_map(checks4)["RiskName"]["oldPdfValue"] == "瑞众福临门（少儿3.0版）年金保险（分红型）"


def test_risk_name_with_comma_inside_parentheses() -> None:
    p3_half = [
        (3, "个人保险合同\n保单验真&时空保单\n投保险种\n瑞众红上红终身寿险(分红型,鑫瑞版)")
    ]
    p3_full = [
        (3, "个人保险合同\n保单验真&时空保单\n投保险种\n瑞众红上红终身寿险（分红型，鑫瑞版）")
    ]
    checks, _, _, _ = extract_policy_core_checks(
        policy_no="2026550000015788", old_pages=p3_half, new_pages=p3_full
    )
    risk = _check_map(checks)["RiskName"]
    assert risk["oldPdfValue"] == "瑞众红上红终身寿险(分红型,鑫瑞版)"
    assert risk["newPdfValue"] == "瑞众红上红终身寿险（分红型，鑫瑞版）"
    assert risk["status"] == "MATCH"


if __name__ == "__main__":
    test_pay_intv_years_bnf_and_valid_date_semantic_parity()
    test_bnf_table_multi_beneficiary_order_independent_and_canonicalization()
    test_cover_page_stacked_risk_name_and_spaced_cjk_labels()
    test_grid_box_bank_account_extraction()
    test_cover_page_missing_risk_name_does_not_fallback_and_strips_book_title_marks()
    test_risk_name_hardened_layouts_and_wrapped_continuations()
    test_risk_name_with_comma_inside_parentheses()
    print("ALL PYTHON POLICY CONTRACT TESTS PASSED")
