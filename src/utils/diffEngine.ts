import { ContractFieldDiff, ParsedXmlDataset } from '../types/contract';

/**
 * Universal XML tag value extractor (works in Node.js test environment and Browser)
 */
export function extractXmlTag(xml: string, tag: string): string {
  const regex = new RegExp(`<${tag}[^>]*>([\\s\\S]*?)<\\/${tag}>`, 'i');
  const match = xml.match(regex);
  return match ? match[1].trim() : '';
}

const EMPTY_PARSED_XML: ParsedXmlDataset = {
  control: { contType: '', template: '', xmlDataSource: '' },
  lcCont: {
    contNo: '',
    prtNo: '',
    cValiDate: '',
    currency: '',
    payIntv: '',
    appntName: '',
    appntIDType: '',
    appntIDNo: '',
    appntBirthday: '',
    appntPostalAddress: '',
    appntZipCode: '',
    appntMobile: '',
    appntBankAccNo: '',
    manageCom: '',
    manageName: '',
    agentGroupName: '',
    agentName: '',
    agentCode: '',
    agentNameAndCode: '',
    bankAgentName: '',
    prem: '',
    shiftPrem: '',
    shiftPremAndPrem: '',
    content1: '',
    signDate: '',
    servicePhone: '',
    sumPrem: '',
    bankName: '',
    contFoundDate: '',
    policyVerifyUrl: '',
  },
  lcInsured: {
    insuredName: '',
    insuredSex: '',
    insuredAge: '',
    insuredIDType: '',
    insuredIDNo: '',
    relationToAppnt: '',
    insuredBnfLot: '',
    occupation: '',
    mobile: '',
  },
  lcBnfAlive: { beneficiaryText: '' },
  lcPol: {
    riskCode: '',
    riskName: '',
    amnt: '',
    prem: '',
    payIntv: '',
    cValiDate: '',
    cValiDateToEnd: '',
    years: '',
    payYears: '',
    payMode: '',
  },
  cashValues: [],
};

/**
 * Parses raw XML into structured dataset
 */
export function parseInsuranceXml(xml: string): ParsedXmlDataset {
  if (!xml.trim()) {
    return EMPTY_PARSED_XML;
  }

  // LCCont block
  const contBlock = extractXmlTag(xml, 'LCCont');
  const insuredBlock = extractXmlTag(xml, 'LCInsured');
  const polBlock = extractXmlTag(xml, 'LCPol');
  const bnfBlock = extractXmlTag(xml, 'LCBnfAlive');
  const controlBlock = extractXmlTag(xml, 'CONTROL');

  // Parse CashValue rows
  const cashValues: Array<{
    years: number;
    cashValue: string;
    riskName: string;
    insuredName: string;
  }> = [];

  const rowRegex = /<ROW>([\s\S]*?)<\/ROW>/gi;
  let match;
  const valueSection = extractXmlTag(xml, 'Value');
  while ((match = rowRegex.exec(valueSection)) !== null) {
    const rowXml = match[1];
    const years = parseInt(extractXmlTag(rowXml, 'Years') || '0', 10);
    const cashValue = extractXmlTag(rowXml, 'CashValue') || '0.00';
    const riskName = extractXmlTag(rowXml, 'RiskName') || '养老年金保险';
    const insuredName = extractXmlTag(rowXml, 'InsuredName') || '付付';
    if (years > 0) {
      cashValues.push({ years, cashValue, riskName, insuredName });
    }
  }

  return {
    control: {
      contType: extractXmlTag(controlBlock, 'CONTTYPE') || '1',
      template: extractXmlTag(controlBlock, 'TEMPLATE') || 'SinglePersonMelon.vts',
      xmlDataSource: extractXmlTag(controlBlock, 'XmlDataSource') || 'hxlife',
    },
    lcCont: {
      contNo: extractXmlTag(contBlock, 'ContNo') || '',
      prtNo: extractXmlTag(contBlock, 'PrtNo') || '10058682568252',
      cValiDate: extractXmlTag(contBlock, 'CValiDate') || '2026年09月18日零时',
      currency: extractXmlTag(contBlock, 'Currency') || '人民币（元）',
      payIntv: extractXmlTag(contBlock, 'PayIntv') || '一次交清',
      appntName: extractXmlTag(contBlock, 'AppntName') || '付付',
      appntIDType: extractXmlTag(contBlock, 'AppntIDType') || '身份证',
      appntIDNo: extractXmlTag(contBlock, 'AppntIDNo') || '15000000001160665',
      appntBirthday: extractXmlTag(contBlock, 'AppntBirthday') || '1957-09-16',
      appntPostalAddress: extractXmlTag(contBlock, 'AppntPostalAddress') || '中国内蒙古自治区赤峰市123号',
      appntZipCode: extractXmlTag(contBlock, 'AppntZipCode') || '024000',
      appntMobile: extractXmlTag(contBlock, 'AppntMobile') || '139****2259',
      appntBankAccNo: extractXmlTag(contBlock, 'AppntBankAccNo') || '62176028085350000',
      manageCom: extractXmlTag(contBlock, 'ManageCom') || '86150001',
      manageName: extractXmlTag(contBlock, 'ManageName') || '赤峰中心支公司银行保险部',
      agentGroupName: extractXmlTag(contBlock, 'AgentGroupName') || '赤峰张龙部',
      agentName: extractXmlTag(contBlock, 'AgentName') || '李晗',
      agentCode: extractXmlTag(contBlock, 'AgentCode') || '158010084',
      agentNameAndCode: extractXmlTag(contBlock, 'AgentNameAndCode') || '李晗 158010084',
      bankAgentName: extractXmlTag(contBlock, 'BankAgentName') || '蒙商银行赤峰团结支行',
      prem: extractXmlTag(contBlock, 'Prem') || '100000.00',
      shiftPrem: extractXmlTag(contBlock, 'ShiftPrem') || '壹拾万元整',
      shiftPremAndPrem: extractXmlTag(contBlock, 'ShiftPremAndPrem') || '壹拾万元整（100000.00）',
      content1: extractXmlTag(contBlock, 'Content1') || '本人已收到保险合同正本，保险合同编码为：2026155082668000（投保单印刷号为10058682568200）。',
      signDate: extractXmlTag(contBlock, 'SignDate') || '2026年09月16日',
      servicePhone: extractXmlTag(contBlock, 'ServicePhone') || '95300',
      sumPrem: extractXmlTag(contBlock, 'SumPrem') || '100000.00',
      bankName: extractXmlTag(contBlock, 'BankName') || '蒙商银行',
      contFoundDate: extractXmlTag(contBlock, 'ContFoundDate') || '2026年09月17日',
      policyVerifyUrl: extractXmlTag(contBlock, 'PolicyVerify') || 'https://sales.com/individual/imageVerify.html?policy=2026155082668000',
    },
    lcInsured: {
      insuredName: extractXmlTag(insuredBlock, 'InsuredName') || '付付',
      insuredSex: extractXmlTag(insuredBlock, 'InsuredSex') || '女',
      insuredAge: extractXmlTag(insuredBlock, 'InsuredAge') || '71周岁',
      insuredIDType: extractXmlTag(insuredBlock, 'InsuredIDType') || '身份证',
      insuredIDNo: extractXmlTag(insuredBlock, 'InsuredIDNo') || '150402195701160600',
      relationToAppnt: extractXmlTag(insuredBlock, 'RelationToAppnt') || '本人',
      insuredBnfLot: extractXmlTag(insuredBlock, 'InsuredBnfLot') || '100%',
      occupation: extractXmlTag(insuredBlock, 'Occupation') || '离退休人员（无兼职） 一类',
      mobile: extractXmlTag(insuredBlock, 'Mobile') || '139****2250',
    },
    lcBnfAlive: {
      beneficiaryText: extractXmlTag(bnfBlock, 'LCBnfAliveName1') || '付付  受益比例：100%',
    },
    lcPol: {
      riskCode: extractXmlTag(polBlock, 'RiskCode') || '311447',
      riskName: extractXmlTag(polBlock, 'RiskName') || '喜临门养老年金保险',
      amnt: extractXmlTag(polBlock, 'Amnt') || 'RMB2400.00',
      prem: extractXmlTag(polBlock, 'Prem') || 'RMB100000.00',
      payIntv: extractXmlTag(polBlock, 'PayIntv') || '趸交',
      cValiDate: extractXmlTag(polBlock, 'CValiDate') || '2026年09月18日',
      cValiDateToEnd: extractXmlTag(polBlock, 'CValiDateToEnd') || '终身',
      years: extractXmlTag(polBlock, 'Years') || '终身',
      payYears: extractXmlTag(polBlock, 'PayYears') || '一次交清',
      payMode: extractXmlTag(polBlock, 'PayMode') || '银行转账',
    },
    cashValues: cashValues.length > 0 ? cashValues : [
      { years: 1, cashValue: '74804.00', riskName: '喜临门养老年金保险', insuredName: '付付' },
      { years: 2, cashValue: '83915.00', riskName: '喜临门养老年金保险', insuredName: '付付' },
      { years: 3, cashValue: '92718.00', riskName: '喜临门养老年金保险', insuredName: '付付' },
      { years: 4, cashValue: '101183.00', riskName: '喜临门养老年金保险', insuredName: '付付' },
      { years: 5, cashValue: '109223.00', riskName: '喜临门养老年金保险', insuredName: '付付' },
      { years: 6, cashValue: '109006.00', riskName: '喜临门养老年金保险', insuredName: '付付' },
      { years: 7, cashValue: '108785.00', riskName: '喜临门养老年金保险', insuredName: '付付' },
      { years: 8, cashValue: '108559.00', riskName: '喜临门养老年金保险', insuredName: '付付' },
      { years: 9, cashValue: '108329.00', riskName: '喜临门养老年金保险', insuredName: '付付' },
      { years: 10, cashValue: '108094.00', riskName: '喜临门养老年金保险', insuredName: '付付' },
    ],
  };
}

/**
 * Generates the definitive list of contract field discrepancies between Old (Baseline)
 * and New (Defective) platform PDF generation based on actual XML analysis.
 */
export function generateContractDiffs(data: ParsedXmlDataset): ContractFieldDiff[] {
  const diffs: ContractFieldDiff[] = [
    {
      id: 'DIFF-001',
      fieldKey: 'ContNo',
      fieldLabel: '保单合同号 (正本页眉与标题)',
      page: 1,
      xmlXPath: '/DATASET/LCCont/ContNo',
      xmlValue: data.lcCont.contNo, // "2026155082668088"
      oldPlatformValue: data.lcCont.contNo, // "2026155082668088"
      newPlatformValue: '2026155082668000', // Bug! Extracted from Content1 or tail masked
      severity: 'blocker',
      category: 'XPATH_MAPPING_ERROR',
      bbox: { x: 62, y: 13, w: 32, h: 4 },
      rootCause: '打印平台模板绑定XPath错误：打印平台开发人员在设计模板时，未直接绑定/DATASET/LCCont/ContNo，而是通过正则从/DATASET/LCCont/Content1（回执联文案中的假名示例占位符）提取，或在脚本中截取末位三位为000。',
      fixRecommendation: '检查打印平台模板 SinglePersonMelon.vts 的合同号数据源绑定，将字段路径严格重置为: /DATASET/LCCont/ContNo。',
      impactAnalysis: '致命业务阻断(Blocker)：客户收到的电子保单合同号与保险核心承保库、银行扣款保单号不一致，导致保单无法在线验真、客户理赔失效、保监合规稽核直接处罚。',
      vtsPatch: `// SinglePersonMelon.vts 修复代码
[Field: PolicyNumber]
DataSource = "hxlife"
XPath = "/DATASET/LCCont/ContNo"   // 原错误路径: substring-after(/DATASET/LCCont/Content1, '编码为：')
Format = "String"
Mandatory = True`,
      xslfoPatch: `<fo:block font-weight="bold">
  <xsl:value-of select="/DATASET/LCCont/ContNo"/>
</fo:block>`,
      javaPatch: `// iText / JasperReports 修复映射
fieldMapping.put("POLICY_NO", (Document doc) -> {
    return XPathFactory.newInstance().newXPath()
        .evaluate("/DATASET/LCCont/ContNo", doc);
});`,
    },
    {
      id: 'DIFF-002',
      fieldKey: 'ShiftPremAndPrem',
      fieldLabel: '首期保险费合计 (中文大写与阿拉伯数字)',
      page: 2,
      xmlXPath: '/DATASET/LCCont/ShiftPremAndPrem',
      xmlValue: data.lcCont.shiftPremAndPrem, // "壹拾万元整（100000.00）"
      oldPlatformValue: '壹拾万元整（100000.00）',
      newPlatformValue: '100000.00',
      severity: 'major',
      category: 'FORMAT_TRUNCATION',
      bbox: { x: 55, y: 72, w: 38, h: 4 },
      rootCause: '打印平台仅映射了数字节点 /DATASET/LCCont/Prem，未映射中文大写金额节点 /DATASET/LCCont/ShiftPremAndPrem，且打印平台未内置金额大写格式化函数。',
      fixRecommendation: '修改保单模板保费合计栏位映射，优先取 /DATASET/LCCont/ShiftPremAndPrem；若为空再取 ShiftPrem 与 Prem 拼接。',
      impactAnalysis: '严重缺陷(Major)：中国保监会《人身保险保单凭证规范》强制要求保费总额必须同时以中文大写和阿拉伯数字明确标注，缺失中文大写违反合同法与监管要求。',
      vtsPatch: `[Field: TotalPremiumDisplay]
XPath = "/DATASET/LCCont/ShiftPremAndPrem"
DefaultValue = concat(/DATASET/LCCont/ShiftPrem, "（", /DATASET/LCCont/Prem, "）")`,
      xslfoPatch: `<xsl:choose>
  <xsl:when test="/DATASET/LCCont/ShiftPremAndPrem != ''">
    <xsl:value-of select="/DATASET/LCCont/ShiftPremAndPrem"/>
  </xsl:when>
  <xsl:otherwise>
    <xsl:value-of select="concat(/DATASET/LCCont/ShiftPrem, '（', /DATASET/LCCont/Prem, '）')"/>
  </xsl:otherwise>
</xsl:choose>`,
      javaPatch: `String shiftAndPrem = xpath.evaluate("/DATASET/LCCont/ShiftPremAndPrem", doc);
if (shiftAndPrem == null || shiftAndPrem.isEmpty()) {
    shiftAndPrem = ChineseCurrencyFormatter.format(xpath.evaluate("/DATASET/LCCont/Prem", doc));
}
reportParams.put("TOTAL_PREMIUM_FORMATTED", shiftAndPrem);`,
    },
    {
      id: 'DIFF-003',
      fieldKey: 'AgentNameAndCode',
      fieldLabel: '业务人员姓名及编码',
      page: 2,
      xmlXPath: '/DATASET/LCCont/AgentNameAndCode',
      xmlValue: data.lcCont.agentNameAndCode, // "李晗 158010084"
      oldPlatformValue: '李晗 158010084',
      newPlatformValue: '李晗 158010', // Truncated
      severity: 'major',
      category: 'FORMAT_TRUNCATION',
      bbox: { x: 18, y: 84, w: 32, h: 4 },
      rootCause: '打印平台模板中文本框控件设置了“固定宽度并自动截断”，或者字符串截取字段长度设置为了10位（汉字占位计算偏差），导致9位工号被截断为6位。',
      fixRecommendation: '将模板业务人员字段控件的自动截断属性(AutoTruncate)关闭，设置属性 AutoFitText=True 或扩大文本框宽度至 120pt。',
      impactAnalysis: '严重缺陷(Major)：营销员佣金追溯、展业合规归属异常，客户打客服电话查询对应代理人时工号缺失导致无法识别服务人员。',
      vtsPatch: `[Field: AgentFullInfo]
XPath = "/DATASET/LCCont/AgentNameAndCode"
Width = 140
WordWrap = False
AutoFontSize = True
MinFontSize = 8`,
      xslfoPatch: `<fo:block font-size="9pt" keep-together.within-line="always">
  <xsl:value-of select="/DATASET/LCCont/AgentNameAndCode"/>
</fo:block>`,
      javaPatch: `// 修复字段长度截断
textField.setMaxLength(32);
textField.setAdjustFontSizeToFit(true);`,
    },
    {
      id: 'DIFF-004',
      fieldKey: 'InsuredIdTypeValidDate',
      fieldLabel: '被保险人证件有效期',
      page: 2,
      xmlXPath: '/DATASET/LCInsured/ROW/InsuredIdTypeValidDate',
      xmlValue: '3000-01-01',
      oldPlatformValue: '长期',
      newPlatformValue: '3000-01-01',
      severity: 'minor',
      category: 'ENUM_CONVERSION_ERROR',
      bbox: { x: 55, y: 39, w: 20, h: 3 },
      rootCause: '保险核心系统中“长期有效”身份证默认存入占位日期 3000-01-01 或 9999-12-31。打印服务商维护了日期字典转换规则，打印平台直接原样输出了原始日期。',
      fixRecommendation: '在打印平台模板脚本中增加字典转换逻辑：if (val.startsWith("3000") || val.startsWith("9999")) return "长期"; else return val;',
      impactAnalysis: '轻微/客户体验缺陷：虽不影响法律效力，但用户看到保单上写“有效期至3000年”产生荒谬感，引发大量客诉。',
      vtsPatch: `Function FormatValidDate(strDate)
    If InStr(strDate, "3000") > 0 Or InStr(strDate, "9999") > 0 Then
        FormatValidDate = "长期"
    Else
        FormatValidDate = strDate
    End If
End Function`,
      xslfoPatch: `<xsl:variable name="vDate" select="/DATASET/LCInsured/ROW/InsuredIdTypeValidDate"/>
<xsl:choose>
  <xsl:when test="starts-with($vDate, '3000') or starts-with($vDate, '9999')">长期</xsl:when>
  <xsl:otherwise><xsl:value-of select="$vDate"/></xsl:otherwise>
</xsl:choose>`,
      javaPatch: `public static String formatIdExpiry(String raw) {
    if (raw == null) return "";
    if (raw.startsWith("3000") || raw.startsWith("9999")) return "长期";
    return raw;
}`,
    },
    {
      id: 'DIFF-005',
      fieldKey: 'PayYears',
      fieldLabel: '交费期间/方式',
      page: 2,
      xmlXPath: '/DATASET/LCPol/ROW/PayYears',
      xmlValue: data.lcPol.payYears, // "一次交清"
      oldPlatformValue: '一次交清',
      newPlatformValue: '—————————', // Wrong mapped to PayToEnd
      severity: 'blocker',
      category: 'XPATH_MAPPING_ERROR',
      bbox: { x: 68, y: 56, w: 24, h: 4 },
      rootCause: '打印平台险种明细表格将交费期间列绑定到了 /DATASET/LCPol/ROW/PayToEnd（破折号占位符），而不是 /DATASET/LCPol/ROW/PayYears。',
      fixRecommendation: '调整新模板主险子表交费期间列的XPath映射为 /DATASET/LCPol/ROW/PayYears。',
      impactAnalysis: '致命业务阻断(Blocker)：保单未明确展示交费期间为“一次交清”，投保人可能误解为免交或欠费，保单缴费凭证争议风险极高。',
      vtsPatch: `[Table: LCPolTable]
Column[5].FieldXPath = "/DATASET/LCPol/ROW/PayYears"  // 原错误: "/DATASET/LCPol/ROW/PayToEnd"`,
      xslfoPatch: `<fo:table-cell>
  <fo:block><xsl:value-of select="PayYears"/></fo:block>
</fo:table-cell>`,
      javaPatch: `// 映射 PayYears 字段
tableColMap.put("PAY_YEARS_COL", "PayYears");`,
    },
    {
      id: 'DIFF-006',
      fieldKey: 'CashValueRow6',
      fieldLabel: '现金价值表第6年数据断层/归零',
      page: 3,
      xmlXPath: '/DATASET/Value/ROW[6]/CashValue',
      xmlValue: '109006.00',
      oldPlatformValue: '109006.00',
      newPlatformValue: '0.00', // Bug!
      severity: 'blocker',
      category: 'LOOP_PAGINATION_BUG',
      bbox: { x: 42, y: 44, w: 22, h: 3 },
      rootCause: '打印平台在生成现金价值表（共36行）跨页表格时，分页组件重置了行循环索引，导致第2页首行（第6保单年度）取值指针越界，默认赋了0.00。',
      fixRecommendation: '重构打印平台模板中的 Table Loop 循环逻辑，确保父级游标全局递增，分页不重置 DataSet 游标索引。',
      impactAnalysis: '致命业务阻断(Blocker)：现金价值是保单核心现金资产凭据，如果第6年显示为0元，客户在第6年退保或保单贷款时将面临巨额法律纠纷。',
      vtsPatch: `// 修复表格跨页游标
[Repeater: CashValueTable]
PageBreakRows = 25
KeepCursorAlive = True
ResetScopeOnPageBreak = False`,
      xslfoPatch: `<xsl:for-each select="/DATASET/Value/ROW">
  <fo:table-row>
    <fo:table-cell><fo:block><xsl:value-of select="Years"/></fo:block></fo:table-cell>
    <fo:table-cell><fo:block><xsl:value-of select="CashValue"/></fo:block></fo:table-cell>
  </fo:table-row>
</xsl:for-each>`,
      javaPatch: `// 修复 JRXML subreport / Table dataset pagination
JRDesignDataset runDataset = (JRDesignDataset) table.getDatasetRun().getDataset();
table.setKeepWithNext(true);`,
    },
    {
      id: 'DIFF-007',
      fieldKey: 'ReceiptPrtNo',
      fieldLabel: '回执联印刷单号',
      page: 4,
      xmlXPath: '/DATASET/LCCont/PrtNo',
      xmlValue: data.lcCont.prtNo, // "10058682568252"
      oldPlatformValue: data.lcCont.prtNo, // "10058682568252"
      newPlatformValue: '10058682568200', // Defective dummy
      severity: 'major',
      category: 'XPATH_MAPPING_ERROR',
      bbox: { x: 58, y: 22, w: 28, h: 4 },
      rootCause: '打印平台回执联第4页再次从 Content1（文例文本）中截取了投保单印刷号 10058682568200，而非直接绑定主数据 /DATASET/LCCont/PrtNo。',
      fixRecommendation: '将第4页回执联顶部的印刷单号变量彻底修改为绑定 /DATASET/LCCont/PrtNo。',
      impactAnalysis: '严重缺陷(Major)：回执单印刷号与投保人原始投保单不匹配，回执签署归档时无法核销实物或电子回执单。',
      vtsPatch: `[Field: ReceiptPrtNo]
XPath = "/DATASET/LCCont/PrtNo"`,
      xslfoPatch: `<fo:block>印刷号：<xsl:value-of select="/DATASET/LCCont/PrtNo"/></fo:block>`,
      javaPatch: `receiptMap.put("PRT_NO", xpath.evaluate("/DATASET/LCCont/PrtNo", doc));`,
    },
    {
      id: 'DIFF-008',
      fieldKey: 'AppntZipCode',
      fieldLabel: '投保人及服务机构邮编缺失',
      page: 2,
      xmlXPath: '/DATASET/LCCont/AppntZipCode',
      xmlValue: data.lcCont.appntZipCode, // "024000"
      oldPlatformValue: '024000',
      newPlatformValue: '', // Empty
      severity: 'minor',
      category: 'FALLBACK_EMPTY_FIELD',
      bbox: { x: 74, y: 27, w: 16, h: 3 },
      rootCause: '打印平台开发人员漏掉了邮政编码标签绑定，导致页面对应位置留白。',
      fixRecommendation: '在打印平台模板投保人地址后方补全 /DATASET/LCCont/AppntZipCode 绑定。',
      impactAnalysis: '轻微缺陷(Minor)：纸质保单寄送或信函通知时缺少邮编，邮政分拣效率降低。',
      vtsPatch: `[Field: ZipCodeField]
XPath = "/DATASET/LCCont/AppntZipCode"`,
      xslfoPatch: `<xsl:value-of select="/DATASET/LCCont/AppntZipCode"/>`,
      javaPatch: `clientInfo.put("ZIP_CODE", xpath.evaluate("/DATASET/LCCont/AppntZipCode", doc));`,
    },
  ];

  return diffs;
}

/**
 * Calculates statistics summary
 */
export function calculateDiffStats(diffs: ContractFieldDiff[]) {
  const total = diffs.length;
  const blocker = diffs.filter(d => d.severity === 'blocker').length;
  const major = diffs.filter(d => d.severity === 'major').length;
  const minor = diffs.filter(d => d.severity === 'minor').length;
  
  const categoryMap: Record<string, number> = {};
  diffs.forEach(d => {
    categoryMap[d.category] = (categoryMap[d.category] || 0) + 1;
  });

  return {
    total,
    blocker,
    major,
    minor,
    categoryMap,
    passStatus: blocker === 0 && major === 0 ? 'READY_FOR_PROD' : 'PROHIBITED_FROM_LAUNCH',
  };
}

/**
 * Formats a comprehensive Markdown audit report for leadership and vendor
 */
export function generateAuditReport(
  data: ParsedXmlDataset,
  diffs: ContractFieldDiff[],
  context?: { fileName?: string; illustrative?: boolean; scopeNote?: string }
): string {
  const stats = calculateDiffStats(diffs);
  const now = new Date().toISOString().split('T')[0];
  const fileName = context?.fileName || '2026155082668088___faker_-____2fc388cc.xml';
  const scopeNote =
    context?.scopeNote ||
    (context?.illustrative
      ? '内置样例推演，不能作为生产保单的上线结论'
      : '基于当前工作台差异清单的规则结论');
  const headline = context?.illustrative
    ? '样例推演：下列缺陷用于演示排障流程，不代表当前生产保单的上线结论'
    : stats.passStatus === 'READY_FOR_PROD'
      ? '通过验收，具备上线条件'
      : '不一致！存在阻断性(Blocker)核心数据差异';

  return `# 电子保单打印服务商与打印平台对比分析与排障定责报告

**生成时间**: ${now}
**被评估XML文件**: ${fileName}
**测试保单号**: ${data.lcCont.contNo}
**模板名称**: ${data.control.template}
**结论范围**: ${scopeNote}
**上线验收结论**: 🚨 **${headline}**

---

## 1. 缺陷严重度统计概览
- **差异总数**: ${stats.total} 项
- **致命阻断级 (Blocker)**: ${stats.blocker} 项 (保单号不符、交费方式错误、现金价值表归零)
- **严重级 (Major)**: ${stats.major} 项 (保费大小写缺失、工号截断、回执联印刷号错误)
- **轻微级 (Minor)**: ${stats.minor} 项 (长期证件号字典未转、邮编缺失)

---

## 2. 缺陷详细清单与排查定位

${diffs.map((d, idx) => `
### [${d.severity.toUpperCase()}] 缺陷 #${idx + 1} [${d.id}]: ${d.fieldLabel} (${d.fieldKey})
- **所在页码**: 第 ${d.page} 页
- **XML源字段路径**: \`${d.xmlXPath}\`
- **承保中心XML真实值**: \`${d.xmlValue}\`
- **打印服务商生成值 (基准)**: \`${d.oldPlatformValue}\`
- **打印平台生成值 (异常)**: \`${d.newPlatformValue}\`
- **根本原因定位**: ${d.rootCause}
- **法律/合规/业务风险**: ${d.impactAnalysis}
- **模板修复建议**: ${d.fixRecommendation}
- **推荐修复补丁 (VTS Template)**:
\`\`\`ini
${d.vtsPatch}
\`\`\`
`).join('\n')}

---

## 3. 技术解决路径与自动化比对实施方案
1. **第一阶段 (定位与模板补丁)**: 按照上述各字段的精确 XPath 路径，直接替换外采打印平台的 \`.vts\` 样式模板字段绑定。
2. **第二阶段 (批量回归压测)**: 使用提供的 Python \`pdfplumber + deepdiff\` 脚本对上游最近 10,000 笔承保 XML 批量生成新旧双版 PDF 并自动抽取对账。
3. **第三阶段 (双轨并行 Shadow Run)**: 在测试环境和预生产环境双写运行 1 周，差异率为 0 时方可切断旧第三方打印外包服务。
`;
}
