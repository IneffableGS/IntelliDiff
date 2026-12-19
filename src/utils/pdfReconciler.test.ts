import test from 'node:test';
import assert from 'node:assert/strict';
import {
  decodeXmlBuffer,
  groupPdfItemsIntoLines,
  reconcileThreeWay,
  computePageLineDiffs,
} from './pdfReconciler';
import { parseInsuranceXml } from './diffEngine';
import { SAMPLE_XML_RAW } from '../data/sampleXml';
import { PdfPageData } from '../types/contract';

test('decodeXmlBuffer decodes UTF-8 XML cleanly', () => {
  const xml = '<?xml version="1.0" encoding="UTF-8"?><DATASET><ContNo>2026155082668088</ContNo></DATASET>';
  const buf = new TextEncoder().encode(xml).buffer;
  const decoded = decodeXmlBuffer(buf);
  assert.match(decoded, /2026155082668088/);
});

test('groupPdfItemsIntoLines reconstructs reading-order lines from coordinates', () => {
  const items = [
    { str: '2026155082668088', x: 300, y: 700, width: 80, height: 12 },
    { str: '保单合同号:', x: 220, y: 700, width: 60, height: 12 },
    { str: '投保人姓名: 付付', x: 100, y: 650, width: 90, height: 12 },
  ];
  const lines = groupPdfItemsIntoLines(items);
  assert.equal(lines.length, 2);
  assert.equal(lines[0], '保单合同号: 2026155082668088');
  assert.equal(lines[1], '投保人姓名: 付付');
});

test('reconcileThreeWay detects real mismatches across XML, Old PDF, and New PDF', () => {
  const parsed = parseInsuranceXml(SAMPLE_XML_RAW);

  const oldPages: PdfPageData[] = [
    {
      pageNumber: 1,
      lines: [
        '保单合同号: 2026155082668088',
        '投保单印刷号: 10058682568252',
        '生效日: 2026年09月18日零时',
      ],
      fullText: '保单合同号: 2026155082668088 投保单印刷号: 10058682568252 生效日: 2026年09月18日零时',
      items: [],
    },
    {
      pageNumber: 2,
      lines: [
        '投保人姓名: 付付 证件号码: 身份证 15000000001160665',
        '邮政编码: 024000',
        '被保险人姓名: 付付 被保险人证件: 150402195701160600',
        '证件有效期: 长期',
        '险种名称: 喜临门养老年金保险 基本保险金额: RMB2400.00 交费期间: 一次交清',
        '首期保险费合计: 壹拾万元整（100000.00）',
        '业务人员姓名及编码: 李晗 158010084',
      ],
      fullText:
        '投保人姓名: 付付 证件号码: 身份证 15000000001160665 邮政编码: 024000 被保险人姓名: 付付 被保险人证件: 150402195701160600 证件有效期: 长期 险种名称: 喜临门养老年金保险 基本保险金额: RMB2400.00 交费期间: 一次交清 首期保险费合计: 壹拾万元整（100000.00） 业务人员姓名及编码: 李晗 158010084',
      items: [],
    },
  ];

  const newPages: PdfPageData[] = [
    {
      pageNumber: 1,
      lines: [
        '保单合同号: 2026155082668000',
        '投保单印刷号: 10058682568200',
        '生效日: 2026年09月18日零时',
      ],
      fullText: '保单合同号: 2026155082668000 投保单印刷号: 10058682568200 生效日: 2026年09月18日零时',
      items: [],
    },
    {
      pageNumber: 2,
      lines: [
        '投保人姓名: 付付 证件号码: 身份证 15000000001160665',
        '邮政编码:',
        '被保险人姓名: 付付 被保险人证件: 150402195701160600',
        '证件有效期: 3000-01-01',
        '险种名称: 喜临门养老年金保险 基本保险金额: RMB2400.00 交费期间: —————————',
        '首期保险费合计: 100000.00',
        '业务人员姓名及编码: 李晗 158010',
      ],
      fullText:
        '投保人姓名: 付付 证件号码: 身份证 15000000001160665 邮政编码: 被保险人姓名: 付付 被保险人证件: 150402195701160600 证件有效期: 3000-01-01 险种名称: 喜临门养老年金保险 基本保险金额: RMB2400.00 交费期间: ————————— 首期保险费合计: 100000.00 业务人员姓名及编码: 李晗 158010',
      items: [],
    },
  ];

  const result = reconcileThreeWay(parsed, SAMPLE_XML_RAW, oldPages, newPages);

  const contNoCheck = result.checks.find((c) => c.fieldKey === 'ContNo');
  assert.ok(contNoCheck);
  assert.equal(contNoCheck.xmlValue, '2026155082668088');
  assert.equal(contNoCheck.oldPdfValue, '2026155082668088');
  assert.equal(contNoCheck.newPdfValue, '2026155082668000');
  assert.equal(contNoCheck.status, 'NEW_PLATFORM_ERR');

  const validDateCheck = result.checks.find((c) => c.fieldKey === 'InsuredIdTypeValidDate');
  assert.ok(validDateCheck);
  assert.equal(validDateCheck.oldPdfValue, '长期');
  assert.equal(validDateCheck.newPdfValue, '3000-01-01');
  assert.equal(validDateCheck.status, 'OLD_PLATFORM_DIFF');

  const agentCheck = result.checks.find((c) => c.fieldKey === 'AgentNameAndCode');
  assert.equal(agentCheck, undefined);

  assert.equal(result.diffs.length >= 5, true);
  assert.equal(result.lineDiffs.length >= 7, true);
});

test('reconcileThreeWay extracts tabular Amnt and skips blank ShiftPremAndPrem placeholder on earlier pages', () => {
  const parsed = parseInsuranceXml(SAMPLE_XML_RAW);

  const oldPages: PdfPageData[] = [
    {
      pageNumber: 6,
      lines: [
        '险种名称 基本保险金额/ 份数/ 档次 每期保险费 保险期间 交费年期 交费频率',
        '瑞众聚宝盆（鑫瑞版）终身寿险 RMB44950.00 RMB10000.00 终身 5年 年交',
        '首期保险费合计：（本栏以下空白）',
      ],
      fullText:
        '险种名称 基本保险金额/ 份数/ 档次 每期保险费 保险期间 交费年期 交费频率\n瑞众聚宝盆（鑫瑞版）终身寿险 RMB44950.00 RMB10000.00 终身 5年 年交\n首期保险费合计：（本栏以下空白）',
      items: [],
    },
    {
      pageNumber: 10,
      lines: [
        '主附险 代码 险种名称 基本保险金额（元）/份数 保障期间 每期保险费（元）',
        '311114 瑞众聚宝盆（鑫瑞版）终身寿险 RMB44950.00 终身 RMB10000.00 5年 年交',
        '首期保险费合计：（大写）壹万元整 （小写）¥10,000.00元',
      ],
      fullText:
        '主附险 代码 险种名称 基本保险金额（元）/份数 保障期间 每期保险费（元）\n311114 瑞众聚宝盆（鑫瑞版）终身寿险 RMB44950.00 终身 RMB10000.00 5年 年交\n首期保险费合计：（大写）壹万元整 （小写）¥10,000.00元',
      items: [],
    },
  ];

  const result = reconcileThreeWay(parsed, SAMPLE_XML_RAW, oldPages, []);
  const amntCheck = result.checks.find((c) => c.fieldKey === 'Amnt');
  assert.ok(amntCheck);
  assert.equal(amntCheck.oldPdfValue, 'RMB44950.00');

  const premCheck = result.checks.find((c) => c.fieldKey === 'ShiftPremAndPrem');
  assert.ok(premCheck);
  assert.equal(premCheck.oldPdfValue, '（大写）壹万元整 （小写）¥10,000.00元');
});

test('reconcileThreeWay never reports MATCH when only one PDF is uploaded or when both PDFs fail to extract', () => {
  const parsed = parseInsuranceXml(SAMPLE_XML_RAW);

  const singleMatchingPage: PdfPageData[] = [
    {
      pageNumber: 2,
      lines: [
        '交费期间: 一次交清',
        '险种名称: 喜临门养老年金保险',
      ],
      fullText: '交费期间: 一次交清\n险种名称: 喜临门养老年金保险',
      items: [],
    },
  ];

  // Only New PDF uploaded -> must be NEW_MATCH_XML_ONLY, NOT MATCH ("三方一致")
  const newOnly = reconcileThreeWay(parsed, SAMPLE_XML_RAW, [], singleMatchingPage);
  const payNewOnly = newOnly.checks.find((c) => c.fieldKey === 'PayYears');
  assert.equal(payNewOnly?.status, 'NEW_MATCH_XML_ONLY');

  // Only Old PDF uploaded -> must be OLD_MATCH_XML_ONLY, NOT MATCH
  const oldOnly = reconcileThreeWay(parsed, SAMPLE_XML_RAW, singleMatchingPage, []);
  const payOldOnly = oldOnly.checks.find((c) => c.fieldKey === 'PayYears');
  assert.equal(payOldOnly?.status, 'OLD_MATCH_XML_ONLY');

  // Both PDFs uploaded but neither contains BankAccNo -> must be BOTH_DIFF, NOT MATCH (both with XML and without XML)
  const emptyBoth = reconcileThreeWay(parsed, SAMPLE_XML_RAW, singleMatchingPage, singleMatchingPage);
  const bankBoth = emptyBoth.checks.find((c) => c.fieldKey === 'AppntBankAccNo');
  assert.equal(bankBoth?.status, 'BOTH_DIFF');

  const emptyBothNoXml = reconcileThreeWay(parsed, '', singleMatchingPage, singleMatchingPage);
  const bankBothNoXml = emptyBothNoXml.checks.find((c) => c.fieldKey === 'AppntBankAccNo');
  assert.equal(bankBothNoXml?.status, 'BOTH_DIFF');
});

test('reconcileThreeWay extracts 5年 PayYears, InsuredIDNo, and concrete ValidDate despite boilerplate terms', () => {
  const parsed = parseInsuranceXml(SAMPLE_XML_RAW);
  const realLikePages: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '被保险人：内成亦性别：男证件类型：身份证证件号码：140101199010010493',
      ],
      fullText: '被保险人：内成亦性别：男证件类型：身份证证件号码：140101199010010493',
      items: [],
    },
    {
      pageNumber: 6,
      lines: [
        '基本保险金额/险种名称每期保险费保险期间交费年期交费频率份数/档次',
        '保险瑞众聚宝盆（鑫瑞版）终身寿险 RMB44950.00 RMB10000.00 终身 5年年交',
      ],
      fullText:
        '基本保险金额/险种名称每期保险费保险期间交费年期交费频率份数/档次\n保险瑞众聚宝盆（鑫瑞版）终身寿险 RMB44950.00 RMB10000.00 终身 5年年交',
      items: [],
    },
    {
      pageNumber: 9,
      lines: ['证件号码 140101199010010493 证件有效期限： 2044年10月21日长期'],
      fullText: '证件号码 140101199010010493 证件有效期限： 2044年10月21日长期',
      items: [],
    },
    {
      pageNumber: 20,
      lines: ['条款说明：客户可选择一次交清或分期交纳，提供长期保障。'],
      fullText: '条款说明：客户可选择一次交清或分期交纳，提供长期保障。',
      items: [],
    },
  ];

  const res = reconcileThreeWay(parsed, SAMPLE_XML_RAW, [], realLikePages);
  assert.equal(res.checks.find((c) => c.fieldKey === 'PayYears')?.newPdfValue, '5年');
  assert.equal(res.checks.find((c) => c.fieldKey === 'InsuredIDNo')?.newPdfValue, '140101199010010493');
  assert.equal(res.checks.find((c) => c.fieldKey === 'InsuredIdTypeValidDate')?.newPdfValue, '2044年10月21日');
});

test('computePageLineDiffs identifies exact differing lines across pages', () => {
  const oldP: PdfPageData[] = [
    { pageNumber: 1, lines: ['保单号: 111', '姓名: 张三'], fullText: '', items: [] },
  ];
  const newP: PdfPageData[] = [
    { pageNumber: 1, lines: ['保单号: 222', '姓名: 张三'], fullText: '', items: [] },
  ];
  const lineDiffs = computePageLineDiffs(oldP, newP, '<ContNo>111</ContNo>');
  assert.equal(lineDiffs.length, 1);
  assert.equal(lineDiffs[0].oldLine, '保单号: 111');
  assert.equal(lineDiffs[0].newLine, '保单号: 222');
});

test('reconcileThreeWay normalizes semantically identical PayIntv and Years and excludes removed fields', () => {
  const parsed = parseInsuranceXml(SAMPLE_XML_RAW);
  const oldP: PdfPageData[] = [
    {
      pageNumber: 6,
      lines: [
        '险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率',
        '瑞众传家宝（恒盈版）终身寿险 RMB2746000.00 RMB100000.00 被保险人终身 一次交清 趸交',
      ],
      fullText:
        '险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率\n瑞众传家宝（恒盈版）终身寿险 RMB2746000.00 RMB100000.00 被保险人终身 一次交清 趸交',
      items: [],
    },
  ];
  const newP: PdfPageData[] = [
    {
      pageNumber: 6,
      lines: [
        '险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率',
        '瑞众传家宝（恒盈版）终身寿险 RMB2746000.00 RMB100000.00 终身 一次交清 一次交清',
      ],
      fullText:
        '险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率\n瑞众传家宝（恒盈版）终身寿险 RMB2746000.00 RMB100000.00 终身 一次交清 一次交清',
      items: [],
    },
    {
      pageNumber: 19,
      lines: ['三、交费方式：一次交清、3 年交、5 年交、10 年交。'],
      fullText: '三、交费方式：一次交清、3 年交、5 年交、10 年交。',
      items: [],
    },
  ];

  const res = reconcileThreeWay(parsed, SAMPLE_XML_RAW, oldP, newP);
  const payIntv = res.checks.find((c) => c.fieldKey === 'PayIntv');
  const years = res.checks.find((c) => c.fieldKey === 'Years');
  assert.equal(payIntv?.status, 'MATCH');
  assert.equal(years?.status, 'MATCH');
  for (const removed of ['RelationToAppnt', 'RiskCode', 'GetYear', 'BankName', 'AppntZipCode']) {
    assert.equal(
      res.checks.some((c) => c.fieldKey === removed),
      false
    );
  }
});

test('reconcileThreeWay prefers plan-table PayIntv over product-guide option lists', () => {
  // Regression: 8808128326495588 — schedule says 年交, brochure lists 一次交清、3年交…
  const parsed = parseInsuranceXml(SAMPLE_XML_RAW);
  const pages: PdfPageData[] = [
    {
      pageNumber: 6,
      lines: [
        '险种名称 每期保险费 保险期间 交费年期 交费频率',
        '瑞众常青树（多倍6.0版）重大疾 RMB20000.00 RMB1879.20 终身 5年 年交',
      ],
      fullText:
        '险种名称 每期保险费 保险期间 交费年期 交费频率\n瑞众常青树（多倍6.0版）重大疾 RMB20000.00 RMB1879.20 终身 5年 年交',
      items: [],
    },
    {
      pageNumber: 10,
      lines: [
        '主附险代码 险种名称 基本保险金额（元）/份数 保障期间 每期保险费（元） 交费年期 交费频率',
        '111522 瑞众常青树（多倍6.0版）重大疾病保险 RMB20000.00 终身 RMB1879.20 5年 年交',
        '交费方式： 银行自动转账 柜面代收 其他 年金开始领取日： 被保险人年满22周岁后的首个保单周年日',
      ],
      fullText:
        '主附险代码 险种名称 基本保险金额（元）/份数 保障期间 每期保险费（元） 交费年期 交费频率\n111522 瑞众常青树（多倍6.0版）重大疾病保险 RMB20000.00 终身 RMB1879.20 5年 年交\n交费方式： 银行自动转账 柜面代收 其他 年金开始领取日： 被保险人年满22周岁后的首个保单周年日',
      items: [],
    },
    {
      pageNumber: 19,
      lines: [
        '投保范围：0周岁（须出生满28日）至60周岁。',
        '保险期间：终身。',
        ' 交费方式：一次交清、3年交、5年交、6年交、10年交、15年交、18年交、20年交、25年交、30年交。',
      ],
      fullText:
        '投保范围：0周岁（须出生满28日）至60周岁。\n保险期间：终身。\n 交费方式：一次交清、3年交、5年交、6年交、10年交、15年交、18年交、20年交、25年交、30年交。',
      items: [],
    },
  ];

  const res = reconcileThreeWay(parsed, SAMPLE_XML_RAW, pages, pages);
  const payIntv = res.checks.find((c) => c.fieldKey === 'PayIntv');
  assert.equal(payIntv?.oldPdfValue, '年交');
  assert.equal(payIntv?.newPdfValue, '年交');
  assert.equal(payIntv?.page, 6);
});

test('reconcileThreeWay PDF-PDF (no XML) treats format-equivalent values as MATCH but keeps real ContNo mismatches', () => {
  const parsed = parseInsuranceXml(SAMPLE_XML_RAW);
  const oldP: PdfPageData[] = [
    {
      pageNumber: 1,
      lines: [
        '保单合同号: 2026509234238988',
        '基本保险金额: RMB100000.00',
        '证件有效期限： 长期',
      ],
      fullText: '保单合同号: 2026509234238988 基本保险金额: RMB100000.00 证件有效期限： 长期',
      items: [],
    },
  ];
  const newP: PdfPageData[] = [
    {
      pageNumber: 1,
      lines: [
        '保单合同号: 8808128326495588',
        '基本保险金额: 100000.00',
        '证件有效期限： 3000-01-01',
      ],
      fullText: '保单合同号: 8808128326495588 基本保险金额: 100000.00 证件有效期限： 3000-01-01',
      items: [],
    },
  ];

  const res = reconcileThreeWay(parsed, '', oldP, newP);
  const contNo = res.checks.find((c) => c.fieldKey === 'ContNo');
  const amnt = res.checks.find((c) => c.fieldKey === 'Amnt');
  const validDate = res.checks.find((c) => c.fieldKey === 'InsuredIdTypeValidDate');
  assert.equal(contNo?.status, 'NEW_PLATFORM_ERR');
  assert.equal(amnt?.status, 'MATCH');
  assert.equal(validDate?.status, 'MATCH');
});

test('reconcileThreeWay accurately compares PayIntv across glued columns, payment channels, checkboxes, and monthly/single-pay fallbacks', () => {
  const parsed = parseInsuranceXml('');

  // Case 1: Old PDF has payment channel line + glued table "终身一次交清一次交清"; New PDF has "被保险人终身 一次交清 趸交" + brochure option list
  const oldP: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '交费方式：银行自动转账 柜面代收 其他',
        '险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率',
        '瑞众传家宝（恒盈版）终身寿险 RMB2746000.00 RMB100000.00 终身一次交清一次交清',
      ],
      fullText:
        '交费方式：银行自动转账 柜面代收 其他\n险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率\n瑞众传家宝（恒盈版）终身寿险 RMB2746000.00 RMB100000.00 终身一次交清一次交清',
      items: [],
    },
  ];
  const newP: PdfPageData[] = [
    {
      pageNumber: 6,
      lines: [
        '险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率',
        '瑞众传家宝（恒盈版）终身寿险 RMB2746000.00 RMB100000.00 被保险人终身 一次交清 趸交',
      ],
      fullText:
        '险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率\n瑞众传家宝（恒盈版）终身寿险 RMB2746000.00 RMB100000.00 被保险人终身 一次交清 趸交',
      items: [],
    },
    {
      pageNumber: 18,
      lines: ['交费方式：一次交清/3年交/5年交/10年交'],
      fullText: '交费方式：一次交清/3年交/5年交/10年交',
      items: [],
    },
  ];

  const res1 = reconcileThreeWay(parsed, '', oldP, newP);
  const pay1 = res1.checks.find((c) => c.fieldKey === 'PayIntv');
  assert.equal(pay1?.oldPdfValue, '一次交清');
  assert.equal(pay1?.newPdfValue, '趸交');
  assert.equal(pay1?.status, 'MATCH');

  // Case 2: Monthly pay in table without 交费频率 header + checkbox form with explicit checkmark
  const oldMonthly: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '险种名称 基本保险金额 保险期间 交费年期',
        '某某两全保险 RMB100000.00 20年 10年 月交',
      ],
      fullText: '险种名称 基本保险金额 保险期间 交费年期\n某某两全保险 RMB100000.00 20年 10年 月交',
      items: [],
    },
  ];
  const newMonthly: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: ['交费方式：□一次交清 □年交 □半年交 □季交 ☑月交'],
      fullText: '交费方式：□一次交清 □年交 □半年交 □季交 ☑月交',
      items: [],
    },
  ];
  const res2 = reconcileThreeWay(parsed, '', oldMonthly, newMonthly);
  const pay2 = res2.checks.find((c) => c.fieldKey === 'PayIntv');
  assert.equal(pay2?.oldPdfValue, '月交');
  assert.equal(pay2?.newPdfValue, '月交');
  assert.equal(pay2?.status, 'MATCH');
});

test('reconcileThreeWay accurately compares Years preferring schedule table over clause prose and respecting column order', () => {
  const parsed = parseInsuranceXml('');

  // Old PDF: schedule says 20年 (with PayYears 至60周岁), while later clause says "保险期间：终身。"
  const oldP: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率',
        '瑞众某重大疾病保险 RMB500000.00 RMB8600.00 20年 至60周岁 年交',
      ],
      fullText:
        '险种名称 基本保险金额 每期保险费 保险期间 交费年期 交费频率\n瑞众某重大疾病保险 RMB500000.00 RMB8600.00 20年 至60周岁 年交',
      items: [],
    },
    {
      pageNumber: 20,
      lines: ['条款阅读指引', '保险期间：终身。'],
      fullText: '条款阅读指引\n保险期间：终身。',
      items: [],
    },
  ];
  // New PDF: schedule puts 交费年期 BEFORE 保险期间 and uses "20年期"
  const newP: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '险种名称 基本保险金额 交费年期 保险期间 每期保险费 交费频率',
        '瑞众某重大疾病保险 RMB500000.00 至60周岁 20年期 RMB8600.00 年交',
      ],
      fullText:
        '险种名称 基本保险金额 交费年期 保险期间 每期保险费 交费频率\n瑞众某重大疾病保险 RMB500000.00 至60周岁 20年期 RMB8600.00 年交',
      items: [],
    },
  ];

  const res = reconcileThreeWay(parsed, '', oldP, newP);
  const years = res.checks.find((c) => c.fieldKey === 'Years');
  assert.equal(years?.oldPdfValue, '20年');
  assert.equal(years?.newPdfValue, '20年期');
  assert.equal(years?.page, 5);
  assert.equal(years?.status, 'MATCH');

  // Also test "保至80周岁" vs "至被保险人年满80周岁后的首个保单周年日零时"
  const oldAge: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '险种名称 基本保险金额 保障期间 每期保险费 交费年期',
        '瑞众某养老年金保险 RMB100000.00 保至80周岁 RMB10000.00 5年',
      ],
      fullText:
        '险种名称 基本保险金额 保障期间 每期保险费 交费年期\n瑞众某养老年金保险 RMB100000.00 保至80周岁 RMB10000.00 5年',
      items: [],
    },
  ];
  const newAge: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '保险期间：至被保险人年满80周岁后的首个保单周年日零时',
      ],
      fullText: '保险期间：至被保险人年满80周岁后的首个保单周年日零时',
      items: [],
    },
  ];
  const resAge = reconcileThreeWay(parsed, '', oldAge, newAge);
  const yearsAge = resAge.checks.find((c) => c.fieldKey === 'Years');
  assert.equal(yearsAge?.oldPdfValue, '保至80周岁');
  assert.equal(yearsAge?.status, 'MATCH');
});

test('reconcileThreeWay accurately extracts and compares BnfNames across tables, 法定 variants, and multi-beneficiary lists', () => {
  const parsed = parseInsuranceXml('');

  // Case 1: Inline "身故受益人：法定 生存受益人：被保险人" vs table with "身故受益人信息" -> "法定继承人"
  const oldStatutory: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: ['身故受益人：法定 生存受益人：被保险人'],
      fullText: '身故受益人：法定 生存受益人：被保险人',
      items: [],
    },
  ];
  const newStatutory: PdfPageData[] = [
    {
      pageNumber: 6,
      lines: [
        '身故受益人信息',
        '受益人姓名 性别 证件类型 证件号码 受益顺序 受益比例 与被保险人关系',
        '法定继承人',
        '注：若未指定身故受益人，则为法定受益人。',
      ],
      fullText:
        '身故受益人信息\n受益人姓名 性别 证件类型 证件号码 受益顺序 受益比例 与被保险人关系\n法定继承人\n注：若未指定身故受益人，则为法定受益人。',
      items: [],
    },
  ];
  const res1 = reconcileThreeWay(parsed, '', oldStatutory, newStatutory);
  const bnf1 = res1.checks.find((c) => c.fieldKey === 'BnfNames');
  assert.equal(bnf1?.oldPdfValue, '法定');
  assert.equal(bnf1?.newPdfValue, '法定继承人');
  assert.equal(bnf1?.status, 'MATCH');

  // Case 2: Multi-row named beneficiary table vs inline named list (ignoring clause text)
  const oldNamed: PdfPageData[] = [
    {
      pageNumber: 6,
      lines: [
        '身故保险金受益人： ☑指定 □法定',
        '受益顺序 受益人姓名 性别 证件类型 证件号码 受益比例 与被保险人关系',
        '1 张小明 男 身份证 110101199001011234 50% 配偶',
        '1 李小红 女 身份证 110101201505051234 50% 子女',
        '生存受益人：被保险人',
      ],
      fullText:
        '身故保险金受益人： ☑指定 □法定\n受益顺序 受益人姓名 性别 证件类型 证件号码 受益比例 与被保险人关系\n1 张小明 男 身份证 110101199001011234 50% 配偶\n1 李小红 女 身份证 110101201505051234 50% 子女\n生存受益人：被保险人',
      items: [],
    },
    {
      pageNumber: 25,
      lines: ['条款目录', '受益人故意造成被保险人死亡的，该受益人丧失受益权。'],
      fullText: '条款目录\n受益人故意造成被保险人死亡的，该受益人丧失受益权。',
      items: [],
    },
  ];
  const newNamed: PdfPageData[] = [
    {
      pageNumber: 6,
      lines: ['身故受益人：李小红、张小明'],
      fullText: '身故受益人：李小红、张小明',
      items: [],
    },
  ];
  const res2 = reconcileThreeWay(parsed, '', oldNamed, newNamed);
  const bnf2 = res2.checks.find((c) => c.fieldKey === 'BnfNames');
  assert.equal(bnf2?.oldPdfValue, '张小明、李小红');
  assert.equal(bnf2?.newPdfValue, '李小红、张小明');
  assert.equal(bnf2?.status, 'MATCH');

  // Case 3: Missing beneficiary in new PDF must be detected as NEW_PLATFORM_ERR
  const newMissingOne: PdfPageData[] = [
    {
      pageNumber: 6,
      lines: ['身故受益人：张小明'],
      fullText: '身故受益人：张小明',
      items: [],
    },
  ];
  const res3 = reconcileThreeWay(parsed, '', oldNamed, newMissingOne);
  assert.equal(res3.checks.find((c) => c.fieldKey === 'BnfNames')?.status, 'NEW_PLATFORM_ERR');
});

test('reconcileThreeWay scopes InsuredIdTypeValidDate to 被保险人 (not 投保人/受益人) and normalizes date formats', () => {
  const parsed = parseInsuranceXml('');

  // Case 1: Different 投保人 and 被保险人; old uses "2044年10月21日", new uses date range "2024-10-21至2044-10-21"
  const oldP: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '投保人信息',
        '投保人姓名：王爸爸 证件号码：110101197501011111',
        '证件有效期：2035-01-01',
        '被保险人信息',
        '被保险人姓名：王小明 证件号码：110101201506062222',
        '证件有效期限：2044年10月21日 □长期',
        '身故受益人信息',
        '受益顺序 法定继承人 证件有效期：长期',
      ],
      fullText:
        '投保人信息\n投保人姓名：王爸爸 证件号码：110101197501011111\n证件有效期：2035-01-01\n被保险人信息\n被保险人姓名：王小明 证件号码：110101201506062222\n证件有效期限：2044年10月21日 □长期\n身故受益人信息\n受益顺序 法定继承人 证件有效期：长期',
      items: [],
    },
  ];
  const newP: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '投保人信息                       被保险人信息',
        '投保人姓名：王爸爸               被保险人姓名：王小明',
        '证件有效期：2035-01-01           证件有效期：2024-10-21至2044-10-21',
      ],
      fullText:
        '投保人信息 被保险人信息\n投保人姓名：王爸爸 被保险人姓名：王小明\n证件有效期：2035-01-01 证件有效期：2024-10-21至2044-10-21',
      items: [],
    },
  ];
  const res1 = reconcileThreeWay(parsed, '', oldP, newP);
  const vd1 = res1.checks.find((c) => c.fieldKey === 'InsuredIdTypeValidDate');
  assert.equal(vd1?.oldPdfValue, '2044年10月21日');
  assert.equal(vd1?.newPdfValue, '2044-10-21');
  assert.equal(vd1?.status, 'MATCH');

  // Case 2: Insured has "长期" on the SAME page that also has a beneficiary section mentioning 法定继承人
  const oldLongOnSamePage: PdfPageData[] = [
    {
      pageNumber: 9,
      lines: [
        '投保人姓名：张三 证件有效期：2036-08-08',
        '被保险人姓名：李四 证件有效期：长期有效职业：职员',
        '身故受益人：法定继承人 受益顺序：1',
      ],
      fullText:
        '投保人姓名：张三 证件有效期：2036-08-08\n被保险人姓名：李四 证件有效期：长期有效职业：职员\n身故受益人：法定继承人 受益顺序：1',
      items: [],
    },
  ];
  const newLongOnSamePage: PdfPageData[] = [
    {
      pageNumber: 9,
      lines: [
        '被保险人信息',
        '被保险人姓名：李四 证件有效期：2020-01-01至长期',
      ],
      fullText: '被保险人信息\n被保险人姓名：李四 证件有效期：2020-01-01至长期',
      items: [],
    },
  ];
  const res2 = reconcileThreeWay(parsed, '', oldLongOnSamePage, newLongOnSamePage);
  const vd2 = res2.checks.find((c) => c.fieldKey === 'InsuredIdTypeValidDate');
  assert.equal(vd2?.oldPdfValue, '长期有效');
  assert.equal(vd2?.newPdfValue, '长期');
  assert.equal(vd2?.status, 'MATCH');

  // Case 3: Different 投保人/被保险人 where New PDF omits 被保险人证件有效期 -> must NOT fall back to 投保人 date
  const newMissingInsuredDate: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '投保人信息                       被保险人信息',
        '投保人姓名：王爸爸               被保险人姓名：王小明',
        '证件有效期：2035-01-01           证件有效期：',
      ],
      fullText:
        '投保人信息 被保险人信息\n投保人姓名：王爸爸 被保险人姓名：王小明\n证件有效期：2035-01-01 证件有效期：',
      items: [],
    },
  ];
  const res3 = reconcileThreeWay(parsed, '', oldP, newMissingInsuredDate);
  const vd3 = res3.checks.find((c) => c.fieldKey === 'InsuredIdTypeValidDate');
  assert.equal(vd3?.newPdfValue, '');
  assert.equal(vd3?.status, 'NEW_PLATFORM_ERR');
});

test('groupPdfItemsIntoLines preserves grid-box repeated digits and extracts InsuredIdTypeValidDate across vertical sidebar and notice prose', () => {
  // 1. Grid-box single-character digits spaced 17pt apart (e.g. "110101202001010036") must NOT be deduped,
  //    while true faux-bold double-strike at dx <= 2pt IS deduped.
  const digits = '110101202001010036'.split('');
  const gridItems = [
    { str: '证件号码', x: 89.6, y: 69.3, width: 30, height: 10 },
    ...digits.map((ch, idx) => ({
      str: ch,
      x: 137 + idx * 17,
      y: 69.3,
      width: 3.8,
      height: 10,
    })),
    // Faux-bold duplicate stroke of last digit '6' at +0.6pt
    { str: '6', x: 137 + 17 * 17 + 0.6, y: 69.3, width: 3.8, height: 10 },
    { str: '证件有效期限：', x: 437.7, y: 69.3, width: 52.5, height: 10 },
    { str: '2028年11月21日', x: 520.2, y: 69.3, width: 52.5, height: 10 },
    { str: '长期', x: 588.7, y: 69.3, width: 15, height: 10 },
  ];
  const reconstructed = groupPdfItemsIntoLines(gridItems);
  assert.equal(reconstructed.length, 1);
  assert.match(reconstructed[0], /110101202001010036/);
  assert.match(reconstructed[0], /2028年11月21日/);

  // 2. Real application-form layout: 投保须知 prose mentions 身故保险金受益人, vertical sidebar 被/保/险/人,
  //    disclaimer "★若投保人与被保险人为同一人，则免填此栏。", and distinct Applicant vs Insured validity dates.
  const parsed = parseInsuranceXml('');
  const appFormPages: PdfPageData[] = [
    {
      pageNumber: 5,
      lines: [
        '投保人：陈一性别：男证件类型：身份证证件号码：110101198001010010',
        '被保险人：陈小八性别：男证件类型：身份证证件号码：110101202001010036',
        '身故保险金受益人： 法定受益人',
      ],
      fullText:
        '投保人：陈一性别：男证件类型：身份证证件号码：110101198001010010\n被保险人：陈小八性别：男证件类型：身份证证件号码：110101202001010036\n身故保险金受益人： 法定受益人',
      items: [],
    },
    {
      pageNumber: 9,
      lines: [
        '12.若您未填写身故保险金受益人信息，我公司将依据《中华人民共和国保险法》相关规定',
        '姓名：陈一性别： ✓男女出生日期：1980年01月01日证件类型： ✓身份证其他国籍/地区： 中国',
        '证件号码 110101198001010010 证件有效期限： 2035年05月01日长期',
        '投职业：内勤人员',
        '保联系电话：182****1112',
        '人',
        '投保人授权转账开户行：中国农业银行账户名：陈一银行账号：1234971127489374593',
        '被保险人是投保人的： 本人配偶父母 ✓子女其他 ★若投保人与被保险人为同一人，则免填此栏。',
        '被姓名：陈小八性别： ✓男女出生日期：2020年01月01日证件类型： ✓身份证其他国籍/地区： 中国',
        '保',
        '险',
        '人证件号码 110101202001010036 证件有效期限： 2028年11月21日长期',
      ],
      fullText: [
        '12.若您未填写身故保险金受益人信息，我公司将依据《中华人民共和国保险法》相关规定',
        '姓名：陈一性别： ✓男女出生日期：1980年01月01日证件类型： ✓身份证其他国籍/地区： 中国',
        '证件号码 110101198001010010 证件有效期限： 2035年05月01日长期',
        '投职业：内勤人员',
        '保联系电话：182****1112',
        '人',
        '投保人授权转账开户行：中国农业银行账户名：陈一银行账号：1234971127489374593',
        '被保险人是投保人的： 本人配偶父母 ✓子女其他 ★若投保人与被保险人为同一人，则免填此栏。',
        '被姓名：陈小八性别： ✓男女出生日期：2020年01月01日证件类型： ✓身份证其他国籍/地区： 中国',
        '保',
        '险',
        '人证件号码 110101202001010036 证件有效期限： 2028年11月21日长期',
      ].join('\n'),
      items: [],
    },
    {
      pageNumber: 10,
      lines: [
        '★法定继承人以外的指定受益人，请填写以下信息： ★若不指定身故受益人，免填此栏。',
        '姓名： 国籍： 与被保险人关系： 受益顺序： 职业： 证件有效期： 长期',
      ],
      fullText:
        '★法定继承人以外的指定受益人，请填写以下信息： ★若不指定身故受益人，免填此栏。\n姓名： 国籍： 与被保险人关系： 受益顺序： 职业： 证件有效期： 长期',
      items: [],
    },
  ];
  const res = reconcileThreeWay(parsed, '', [], appFormPages);
  const vd = res.checks.find((c) => c.fieldKey === 'InsuredIdTypeValidDate');
  assert.equal(vd?.newPdfValue, '2028年11月21日');
  assert.equal(vd?.page, 9);
});

test('reconcileThreeWay accurately extracts RiskName from two-column stacked cover pages and wrapped long names', () => {
  const parsed = parseInsuranceXml('');

  // Old PDF: 2D cover-page items matching contract_50e0d41e.pdf (same-Y 保险合同编号 + uncoloned 投保险种)
  const oldItems = [
    { str: '保险合同编号：', x: 95.2, y: 313.4, width: 77, height: 11 },
    { str: '8808128327101488', x: 184, y: 313.4, width: 88, height: 11 },
    { str: '投保险种', x: 362.8, y: 313.4, width: 44, height: 11 },
    { str: '瑞众福临门（少儿3.0版）年金保险（分红型）', x: 362.8, y: 297.2, width: 225.5, height: 11 },
    { str: '投 保 人 姓 名 ：', x: 95.2, y: 290.7, width: 76.7, height: 11 },
    { str: '陈一', x: 184, y: 290.1, width: 22, height: 11 },
    { str: '被保险人姓名：', x: 95.2, y: 268, width: 77, height: 11 },
    { str: '陈小八', x: 184, y: 267.5, width: 33, height: 11 },
  ];
  const oldLines = groupPdfItemsIntoLines(oldItems);
  const oldCover: PdfPageData[] = [
    {
      pageNumber: 1,
      lines: oldLines,
      fullText: oldLines.join('\n'),
      items: oldItems,
    },
  ];

  // New PDF: shifted-Y where 投保人姓名 sorts BEFORE product name + half-width parens
  const newLines = [
    '保险合同编号： 8808128327101488 投保险种',
    '投保人姓名： 陈一',
    '瑞众福临门(少儿3.0版)年金保险(分红型)',
    '被保险人姓名： 陈小八',
  ];
  const newCover: PdfPageData[] = [
    {
      pageNumber: 1,
      lines: newLines,
      fullText: newLines.join('\n'),
      items: [],
    },
  ];

  const res = reconcileThreeWay(parsed, '', oldCover, newCover);
  const risk = res.checks.find((c) => c.fieldKey === 'RiskName');
  assert.equal(risk?.oldPdfValue, '瑞众福临门（少儿3.0版）年金保险（分红型）');
  assert.equal(risk?.newPdfValue, '瑞众福临门(少儿3.0版)年金保险(分红型)');
  assert.equal(risk?.status, 'MATCH');
  assert.equal(res.checks.find((c) => c.fieldKey === 'AppntName')?.oldPdfValue, '陈一');

  // Long (>26 chars) wrapped 2-line product name must NOT truncate
  const longName = '瑞众传家宝（鑫享2026珍藏升级版）终身寿险（分红型）';
  const wrappedOld: PdfPageData[] = [
    {
      pageNumber: 1,
      lines: [
        '保险合同编号： 8808128327101488 投保险种',
        '瑞众传家宝（鑫享2026珍藏升级版）终身寿险',
        '（分红型）',
        '投保人姓名： 陈一',
      ],
      fullText: '',
      items: [],
    },
  ];
  const wrappedNew: PdfPageData[] = [
    {
      pageNumber: 1,
      lines: [`投保险种：${longName}`],
      fullText: `投保险种：${longName}`,
      items: [],
    },
  ];
  const resLong = reconcileThreeWay(parsed, '', wrappedOld, wrappedNew);
  const riskLong = resLong.checks.find((c) => c.fieldKey === 'RiskName');
  assert.equal(riskLong?.oldPdfValue, longName);
  assert.equal(riskLong?.newPdfValue, longName);
  assert.equal(riskLong?.status, 'MATCH');
});

test('reconcileThreeWay accurately extracts AppntBankAccNo from grid-box rows even with Y-baseline shift and spaced formatting', () => {
  const parsed = parseInsuranceXml('');
  const digits = '1234971127489374593'.split('');
  // Simulate 6pt Y-baseline difference between 银行账号 label and grid-box digits
  // (which splits them onto separate lines in groupPdfItemsIntoLines, testing 2D coordinate extraction)
  const oldItems = [
    { str: '银行账号', x: 71.5, y: 382.5, width: 30.8, height: 7.5 },
    ...digits.map((d, idx) => ({
      str: d,
      x: 121 + idx * 22.7,
      y: 388.5,
      width: 3.8,
      height: 7.5,
    })),
  ];
  const oldLines = groupPdfItemsIntoLines(oldItems);
  const oldPages: PdfPageData[] = [
    {
      pageNumber: 4,
      lines: oldLines,
      fullText: oldLines.join('\n'),
      items: oldItems,
    },
  ];
  const newPages: PdfPageData[] = [
    {
      pageNumber: 4,
      lines: ['银行卡号：1234-9711-2748-9374-593'],
      fullText: '银行卡号：1234-9711-2748-9374-593',
      items: [],
    },
  ];

  const res = reconcileThreeWay(parsed, '', oldPages, newPages);
  const acc = res.checks.find((c) => c.fieldKey === 'AppntBankAccNo');
  assert.equal(acc?.oldPdfValue, '1234971127489374593');
  assert.equal(acc?.newPdfValue, '1234971127489374593');
  assert.equal(acc?.status, 'MATCH');
});





test('reconcileThreeWay treats empty cover-page 投保险种 as missing (no fallback to later tables or 【利益演示】) and strips 《》', () => {
  const parsed = parseInsuranceXml('');
  const oldPages: PdfPageData[] = [
    {
      pageNumber: 3,
      lines: [
        '个人保险合同',
        '保险合同编号： 8808128327101488 投保险种',
        '瑞众福临门（少儿3.0版）年金保险（分红型）',
        '投保人姓名： 陈一',
        '被保险人姓名： 陈小八',
      ],
      fullText: '个人保险合同\n保险合同编号： 8808128327101488 投保险种\n瑞众福临门（少儿3.0版）年金保险（分红型）\n投保人姓名： 陈一\n被保险人姓名： 陈小八',
      items: [],
      hasEmbeddedImages: false,
      imageOpCount: 0,
    },
  ];
  const newPages: PdfPageData[] = [
    {
      pageNumber: 3,
      lines: [
        '个人保险合同',
        '保险合同编号： 8808128327101488 投保险种',
        '投保人姓名： 陈一',
        '被保险人姓名： 陈小八',
        '瑞众人寿保险有限责任公司签章',
      ],
      fullText: '个人保险合同\n保险合同编号： 8808128327101488 投保险种\n投保人姓名： 陈一\n被保险人姓名： 陈小八\n瑞众人寿保险有限责任公司签章',
      items: [],
      hasEmbeddedImages: false,
      imageOpCount: 0,
    },
    {
      pageNumber: 6,
      lines: [
        '险种名称 基本保险金额 每期保险费 保险期间 交费年期',
        '瑞众福临门（少儿3.0版）年金保险（分红型） RMB1345.10 RMB10000.00 终身 至18周岁',
      ],
      fullText: '险种名称 基本保险金额 每期保险费 保险期间 交费年期\n瑞众福临门（少儿3.0版）年金保险（分红型） RMB1345.10 RMB10000.00 终身 至18周岁',
      items: [],
      hasEmbeddedImages: false,
      imageOpCount: 0,
    },
    {
      pageNumber: 28,
      lines: [
        '【利益演示】',
        '被保险人：小瑞，男，10周岁',
        '投保产品：《瑞众福临门（少儿3.0版）年金保险（分红型）》',
      ],
      fullText: '【利益演示】\n被保险人：小瑞，男，10周岁\n投保产品：《瑞众福临门（少儿3.0版）年金保险（分红型）》',
      items: [],
      hasEmbeddedImages: false,
      imageOpCount: 0,
    },
  ];

  const res = reconcileThreeWay(parsed, '', oldPages, newPages);
  const risk = res.checks.find((c) => c.fieldKey === 'RiskName');
  assert.equal(risk?.oldPdfValue, '瑞众福临门（少儿3.0版）年金保险（分红型）');
  assert.equal(risk?.newPdfValue, '');
  assert.equal(risk?.status, 'NEW_PLATFORM_ERR');

  // Strip book title marks 《》 on valid cover-page RiskName
  const bookOld: PdfPageData[] = [
    {
      pageNumber: 3,
      lines: ['投保险种：《瑞众福临门（少儿3.0版）年金保险（分红型）》'],
      fullText: '投保险种：《瑞众福临门（少儿3.0版）年金保险（分红型）》',
      items: [],
      hasEmbeddedImages: false,
      imageOpCount: 0,
    },
  ];
  const bookNew: PdfPageData[] = [
    {
      pageNumber: 3,
      lines: ['投保险种：瑞众福临门（少儿3.0版）年金保险（分红型）'],
      fullText: '投保险种：瑞众福临门（少儿3.0版）年金保险（分红型）',
      items: [],
      hasEmbeddedImages: false,
      imageOpCount: 0,
    },
  ];
  const bookRes = reconcileThreeWay(parsed, '', bookOld, bookNew);
  const bookRisk = bookRes.checks.find((c) => c.fieldKey === 'RiskName');
  assert.equal(bookRisk?.oldPdfValue, '瑞众福临门（少儿3.0版）年金保险（分红型）');
  assert.equal(bookRisk?.newPdfValue, '瑞众福临门（少儿3.0版）年金保险（分红型）');
  assert.equal(bookRisk?.status, 'MATCH');
});
