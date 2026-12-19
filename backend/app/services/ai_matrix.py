"""Wire contract for text derived from backend comparison coreChecks."""

from dataclasses import dataclass
import re


FIELD_KEYS = {
    'policy_contract': frozenset({
        'ContNo', 'PrtNo', 'AppntName', 'AppntIDNo', 'InsuredName', 'InsuredIDNo',
        'InsuredIdTypeValidDate', 'RiskName', 'Amnt', 'PayIntv',
        'PayYears', 'Years', 'ShiftPremAndPrem', 'CValiDate', 'AppntBankAccNo', 'BnfNames',
    }),
    'product_manual': frozenset({
        'InsurerName', 'ProductName', 'ClauseReference', 'EligibilityCondition',
        'BenefitScope', 'Exclusions', 'PayoutFormula', 'DisclaimerNote', 'VersionOrFiling',
        'BenefitTableSummary',
    }),
    'generic_doc': frozenset({
        'DocumentDiffSummary',
    }),
}
STATUSES = frozenset({'MATCH', 'OLD_MATCH_XML_ONLY', 'NEW_MATCH_XML_ONLY', 'XML_ONLY',
                      'BOTH_DIFF', 'OLD_PLATFORM_DIFF', 'NEW_PLATFORM_ERR'})
PRIVATE_POLICY_FIELDS = frozenset({
    'ContNo', 'PrtNo', 'AppntName', 'AppntIDNo', 'InsuredName', 'InsuredIDNo',
    'InsuredIdTypeValidDate', 'AppntBankAccNo', 'BnfNames',
})
_NON_TEXT = re.compile(
    r'data\s*:[^\s,]{0,160};\s*base64\s*,|(?:https?|blob)\s*:|<\s*(?:img|svg)\b|'
    r'(?:iVBORw0KGgo|/9j/|R0lGOD|UklGR|JVBERi)[A-Za-z0-9+/=]+|'
    r'[A-Za-z0-9+/_-]{128,}={0,2}|%PDF-|[\x00-\x08\x0b\x0c\x0e-\x1f]', re.IGNORECASE,
)


@dataclass(frozen=True)
class MatrixRow:
    fieldKey: str
    oldPdfValue: str
    newPdfValue: str
    status: str


@dataclass(frozen=True)
class MatrixInput:
    document_type: str
    rows: tuple[MatrixRow, ...]

    @classmethod
    def from_core_checks(cls, document_type: str, checks: list[dict]) -> 'MatrixInput':
        return cls(document_type, tuple(
            MatrixRow(check.get('fieldKey'), check.get('oldPdfValue'), check.get('newPdfValue'), check.get('status'))
            for check in checks if not check.get('exempted')
        ))

    def validate(self) -> None:
        allowed = FIELD_KEYS.get(self.document_type, frozenset())
        if type(self.rows) is not tuple or not 0 < len(self.rows) <= len(allowed):
            raise ValueError('核心矩阵缺失或行数无效')
        keys = set()
        for row in self.rows:
            if type(row) is not MatrixRow or not all(type(value) is str for value in (
                row.fieldKey, row.oldPdfValue, row.newPdfValue, row.status,
            )):
                raise ValueError('核心矩阵字段缺失或类型无效')
            if row.fieldKey not in allowed or row.fieldKey in keys or row.status not in STATUSES:
                raise ValueError('核心矩阵字段、状态或关联无效')
            if row.fieldKey == 'ContNo' and different_policy_numbers(row.oldPdfValue, row.newPdfValue):
                raise ValueError('基准和目标保单号不同，停止发送矩阵')
            if any(_NON_TEXT.search(value) for value in (row.oldPdfValue, row.newPdfValue)):
                raise ValueError('核心矩阵文本含有不支持的数据格式')
            keys.add(row.fieldKey)


def different_policy_numbers(old_value: object, new_value: object) -> bool:
    if not isinstance(old_value, str) or not isinstance(new_value, str):
        return False
    old_number, new_number = old_value.strip().upper(), new_value.strip().upper()
    return bool(old_number and new_number and old_number != new_number)
