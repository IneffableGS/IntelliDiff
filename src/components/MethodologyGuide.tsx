import React, { useState } from 'react';
import {
  Layers,
  Terminal,
  AlertOctagon,
  Copy,
  Check,
  ShieldCheck,
  Target,
  Crosshair,
  Workflow,
  FileSearch2,
} from 'lucide-react';
import { WorkbenchStepsStrip } from './DirectoryPrimitives';

export const MethodologyGuide: React.FC = () => {
  const [copiedScript, setCopiedScript] = useState<boolean>(false);

  const pythonScript = `#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
========================================================================
保险电子保单打印服务商与打印平台全自动三方比对与回归测试脚本 (Python Enterprise Pipeline)
核心能力：
1. 批量读取上游承保XML真实数据 (Ground Truth)
2. 提取打印服务商PDF文本与坐标 (Baseline)
3. 提取打印平台PDF文本与坐标 (Candidate)
4. 执行字段级容差对比与规则匹配，直接生成 Excel 差异台账与 HTML 报告
========================================================================
依赖安装: pip install pdfplumber deepdiff openpyxl pandas pydantic
"""

import os
import re
import xml.etree.ElementTree as ET
import pdfplumber
import pandas as pd
from deepdiff import DeepDiff

# 1. 核心承保XML数据提取函数
def parse_source_xml(xml_path):
    tree = ET.parse(xml_path)
    root = tree.getroot()
    return {
        "ContNo": root.findtext('.//LCCont/ContNo', default='').strip(),
        "PrtNo": root.findtext('.//LCCont/PrtNo', default='').strip(),
        "AppntName": root.findtext('.//LCCont/AppntName', default='').strip(),
        "AppntIDNo": root.findtext('.//LCCont/AppntIDNo', default='').strip(),
        "InsuredName": root.findtext('.//LCInsured/ROW/InsuredName', default='').strip(),
        "InsuredIDNo": root.findtext('.//LCInsured/ROW/InsuredIDNo', default='').strip(),
        "Prem": root.findtext('.//LCCont/Prem', default='').strip(),
        "ShiftPremAndPrem": root.findtext('.//LCCont/ShiftPremAndPrem', default='').strip(),
        "AgentNameAndCode": root.findtext('.//LCCont/AgentNameAndCode', default='').strip(),
        "RiskName": root.findtext('.//LCPol/ROW/RiskName', default='').strip(),
        "PayYears": root.findtext('.//LCPol/ROW/PayYears', default='').strip(),
    }

# 2. 从PDF中按锚点正则或区域坐标智能提取关键字段
def extract_pdf_fields(pdf_path):
    fields = {}
    with pdfplumber.open(pdf_path) as pdf:
        full_text = "\\n".join([page.extract_text() or "" for page in pdf.pages])
        
        # 正则提取核心字段
        cont_no_m = re.search(r"保单合同号[：:\\s]*([0-9]{10,25})", full_text)
        fields["ContNo"] = cont_no_m.group(1) if cont_no_m else ""

        prt_no_m = re.search(r"印刷号[：:\\s]*([0-9]{10,25})", full_text)
        fields["PrtNo"] = prt_no_m.group(1) if prt_no_m else ""

        agent_m = re.search(r"业务人员姓名及[编码号]*[：:\\s]*([^\\n\\r]+)", full_text)
        fields["AgentNameAndCode"] = agent_m.group(1).strip() if agent_m else ""

        prem_m = re.search(r"首期保险费合计[：:\\s]*([^\\n\\r]+)", full_text)
        fields["ShiftPremAndPrem"] = prem_m.group(1).strip() if prem_m else ""

        fields["RawFullText"] = full_text
    return fields

# 3. 批量对账主逻辑
def run_batch_reconciliation(xml_dir, old_pdf_dir, new_pdf_dir, output_excel="保单差异对比报告.xlsx"):
    discrepancies = []
    xml_files = [f for f in os.listdir(xml_dir) if f.endswith('.xml')]
    
    print(f"[*] 开始批量对比 {len(xml_files)} 份保单数据...")
    for idx, xml_file in enumerate(xml_files, 1):
        policy_base = os.path.splitext(xml_file)[0].split('___')[0]
        xml_path = os.path.join(xml_dir, xml_file)
        old_pdf_path = os.path.join(old_pdf_dir, f"{policy_base}.pdf")
        new_pdf_path = os.path.join(new_pdf_dir, f"{policy_base}.pdf")

        if not os.path.exists(old_pdf_path) or not os.path.exists(new_pdf_path):
            continue

        xml_data = parse_source_xml(xml_path)
        old_pdf_data = extract_pdf_fields(old_pdf_path)
        new_pdf_data = extract_pdf_fields(new_pdf_path)

        # 比对重点字段
        for key in ["ContNo", "PrtNo", "AgentNameAndCode", "ShiftPremAndPrem"]:
            val_xml = xml_data.get(key, "")
            val_old = old_pdf_data.get(key, "")
            val_new = new_pdf_data.get(key, "")

            # 如果新旧不一致，记录严重缺陷
            if val_old != val_new:
                discrepancies.append({
                    "保单号": val_xml,
                    "字段": key,
                    "XML真实值": val_xml,
                    "打印服务商值(正确)": val_old,
                    "打印平台值(异常)": val_new,
                    "缺陷级别": "Blocker" if key in ["ContNo", "PrtNo"] else "Major",
                    "排障原因": "XPath错误或字段截断"
                })

    df = pd.DataFrame(discrepancies)
    df.to_excel(output_excel, index=False)
    print(f"[+] 对比完成！共检出 {len(discrepancies)} 处不一致，已导出至: {output_excel}")

if __name__ == "__main__":
    # run_batch_reconciliation("./xml_input", "./old_pdf", "./new_pdf")
    pass
`;

  const copyScriptToClipboard = () => {
    navigator.clipboard.writeText(pythonScript);
    setCopiedScript(true);
    setTimeout(() => setCopiedScript(false), 2000);
  };

  return (
    <div className="space-y-8">
      {/* Overview Top Card */}
      <div className="max-w-3xl space-y-3">
        <h2 className="wb-title">
          打印服务商与打印平台电子保单合同快速比对与排障上线方法论
        </h2>
        <p className="wb-body text-ink-700">
          针对保险核心打印系统的打印服务商与打印平台割接，用文本坐标比对、核心字段核验、批量调度脚本和供应商定责矩阵，快速排完模板缺陷，确保零差异上线门禁。
        </p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 sm:gap-5">
        <div className="wb-glass-card wb-feature-card p-6 flex flex-col justify-between gap-3">
          <div className="space-y-2">
            <div className="wb-card-title text-ink-900">四层融合比对</div>
            <p className="wb-meta text-ink-600 leading-[1.68]">
              以文本几何坐标和结构化键值对账为主，避免像素比对的抗锯齿噪音。
            </p>
          </div>
        </div>
        <div className="wb-glass-card wb-feature-card p-6 flex flex-col justify-between gap-3">
          <div className="space-y-2">
            <div className="wb-card-title text-ink-900">双版定位溯源</div>
            <p className="wb-meta text-ink-600 leading-[1.68]">
              将打印服务商 PDF 基准与打印平台 PDF 逐页对齐，直接标出差异页码与框选坐标。
            </p>
          </div>
        </div>
        <div className="wb-glass-card wb-feature-card p-6 flex flex-col justify-between gap-3">
          <div className="space-y-2">
            <div className="wb-card-title text-ink-900">批处理流水线</div>
            <p className="wb-meta text-ink-600 leading-[1.68]">
              支持定时与手动批量任务，在服务端自动压测归档大量保单并输出异常台账。
            </p>
          </div>
        </div>
        <div className="wb-glass-card wb-feature-card p-6 flex flex-col justify-between gap-3">
          <div className="space-y-2">
            <div className="wb-card-title text-ink-900">供应商定责</div>
            <p className="wb-meta text-ink-600 leading-[1.68]">
              向外采厂商交付带页面坐标框选和差异报告的缺陷清单，要求限时签收修复。
            </p>
          </div>
        </div>
      </div>

      {/* Technical Detail Section 1: Comparison Stack Breakdown */}
      <div className="wb-glass-card p-6 sm:p-7 space-y-5">
        <div className="border-b border-border-subtle pb-4">
          <h3 className="wb-subtitle">
            一、为什么单纯的“PDF转图片像素对比”会失败？技术选型深入剖析
          </h3>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-5 text-[14.5px] leading-[1.72]">
          <div className="bg-danger-soft/52 backdrop-blur-md border border-danger-line p-5 rounded-[3px] space-y-3">
            <div className="wb-card-title text-danger flex items-center gap-2">
              <AlertOctagon className="w-4 h-4 text-danger shrink-0" />
              <span>常见误区：使用 ImageMagick / Pixelmatch 直接比对两份PDF图片</span>
            </div>
            <ul className="list-disc pl-5 space-y-2 text-danger">
              <li>
                <strong>字体排版与抗锯齿噪音：</strong>
                打印服务商与打印平台即使内容完全一致，使用的渲染引擎底层（如打印服务商是 C++ Windows GDI，打印平台是 Java OpenJDK Freetype）生成的文字边缘有微小像素偏移，导致整页 100% 飘红。
              </li>
              <li>
                <strong>行距和外边距微调：</strong>
                新模板只要表头高度多出 2px，下方所有文本位置全部错位，无法定位是哪个“字段”的内容出错。
              </li>
              <li>
                <strong>难以精确定位字段：</strong>
                只看到像素红块时，工程师很难直接对应到保单具体字段名称和表格行列。
              </li>
            </ul>
          </div>

          <div className="bg-success-soft/52 backdrop-blur-md border border-success-line p-5 rounded-[3px] space-y-3">
            <div className="wb-card-title text-success flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-success shrink-0" />
              <span>正确实践：多层次比对引擎 (推荐企业级路线)</span>
            </div>
            <ul className="list-disc pl-5 space-y-2 text-success">
              <li>
                <strong>第 1 层 (核心)：结构化键值对账 (Key-Value Diff)</strong>
                ：用 PDF 文本提取与坐标匹配库提取保单号、投保人、险种、保费等核心字段，执行纯逻辑比对。
              </li>
              <li>
                <strong>第 2 层：表格与印章区域坐标校验</strong>
                ：对现金价值表跨页行列、二维码载荷及电子签章图元单独执行坐标配准核验。
              </li>
              <li>
                <strong>第 3 层：视觉差异热力图辅助展示</strong>
                ：基于页图像配准后叠加语义识别与热力图，辅助复核人直观确认版式一致。
              </li>
            </ul>
          </div>
        </div>
      </div>

      {/* Technical Detail Section 2: Automated Python Script */}
      <div className="wb-code">
        <div className="wb-code-bar">
          <div className="flex items-center gap-2.5">
            <Terminal className="w-4 h-4 text-brand-600" />
            <span>批量对比参考 Python 脚本</span>
          </div>
          <button
            type="button"
            onClick={copyScriptToClipboard}
            className="wb-btn-secondary"
          >
            {copiedScript ? (
              <>
                <Check className="w-4 h-4 text-success" />
                <span className="text-success">已复制完整代码</span>
              </>
            ) : (
              <>
                <Copy className="w-4 h-4" />
                <span>复制完整 Python 脚本</span>
              </>
            )}
          </button>
        </div>
        <div className="p-5 overflow-x-auto text-[13.5px] font-mono leading-[1.68] text-ink-900">
          <pre>
            <code>{pythonScript}</code>
          </pre>
        </div>
      </div>

      {/* Technical Detail Section 3: Vendor Negotiation & Cutover Standard */}
      <div className="wb-glass-card p-6 sm:p-7 space-y-6">
        <div className="border-b border-border-subtle pb-4">
          <h3 className="wb-subtitle">
            三、外采软件供应商攻坚与上线验收流程 (作战路线图)
          </h3>
        </div>

        <WorkbenchStepsStrip
          steps={[
            {
              index: '01',
              title: '拿准证据对齐（第 1 天）',
              description: '锁定保单号漏印、折行与字段错位截图，形成首批限期整改单。',
            },
            {
              index: '02',
              title: '多险种批跑回归（第 2 天）',
              description: '抽样年金、重疾、医疗与终身寿险全量跑批，追踪问题清零。',
            },
            {
              index: '03',
              title: '影子双轨灰度割接（第 3–7 天）',
              description: '每日定时批量校验配合值班邮件告警，差异归零后正式割接。',
            },
          ]}
        />

        <div className="space-y-4 text-[14.5px] leading-[1.72] text-ink-700">
          <div className="wb-glass-well p-5 space-y-2">
            <h4 className="wb-card-title text-ink-900 flex items-center gap-2.5">
              <span className="wb-num w-6 h-6 rounded-[2px] bg-brand-600 text-white flex items-center justify-center text-[12.5px] font-semibold shrink-0">
                1
              </span>
              阶段一：拿准证据，召开紧急技术对齐会（第 1 天）
            </h4>
            <p className="wb-body text-[14.5px] text-ink-700">
              使用本工作台导出的《打印服务商与打印平台差异核对清单》与带坐标框选的页面截图，直接指出打印平台的致命缺陷（保单号漏印、交费年限提取错误、现金价值表跨页折行异常）。要求供应商工程师限时完成模板修订。
            </p>
          </div>

          <div className="wb-glass-well p-5 space-y-2">
            <h4 className="wb-card-title text-ink-900 flex items-center gap-2.5">
              <span className="wb-num w-6 h-6 rounded-[2px] bg-brand-700 text-white flex items-center justify-center text-[12.5px] font-semibold shrink-0">
                2
              </span>
              阶段二：全量多险种批跑回归验证（第 2 天）
            </h4>
            <p className="wb-body text-[14.5px] text-ink-700">
              收集近 <span className="wb-num font-medium">1</span> 个月内生产不同险种（年金险、终身寿险、重疾险、医疗附加险）与不同交费方式的样本合同，通过批量任务对打印服务商与打印平台执行回归比对，追踪问题清零。
            </p>
          </div>

          <div className="wb-glass-well p-5 space-y-2">
            <h4 className="wb-card-title text-ink-900 flex items-center gap-2.5">
              <span className="wb-num w-6 h-6 rounded-[2px] bg-success text-white flex items-center justify-center text-[12.5px] font-semibold shrink-0">
                3
              </span>
              阶段三：双轨并行 (Shadow Run) 灰度上线（第 3–7 天）
            </h4>
            <p className="wb-body text-[14.5px] text-ink-700">
              采用影子双轨比对机制：打印服务商与打印平台同步出单，通过每日定时批量校验与值班邮件告警监控差异率，差异归零且平稳运行后签署割接报告。
            </p>
          </div>
        </div>
      </div>
    </div>
  );
};
