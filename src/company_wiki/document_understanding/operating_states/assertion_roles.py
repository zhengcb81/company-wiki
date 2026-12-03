"""Shared bounded source assertion roles, independent of state/stage projection.

Product heads, local predicates and their argument roles prove a descriptive
assertion. Source purpose and support consume one prepared result; refs or a
recognized stage alone never manufacture an assertion.
"""
from __future__ import annotations

from dataclasses import dataclass
from bisect import bisect_left
from collections.abc import Iterator
from typing import TYPE_CHECKING
import re

from company_wiki.document_model.table_shapes import observe_value_cells
from company_wiki.document_model.text_matching import matching_reading_text
from company_wiki.document_understanding.structure.table_purpose import accounting_field, unbound_numeric_row_role
from .product_reference import product_head_spans
import company_wiki.document_understanding.operating_states.patterns as source_grammar

if TYPE_CHECKING:
    from company_wiki.resource_budget import WorkBudget

# Composition/process indexes and the bounded comma-continuation preparation.
# The assertion owner charges these passes on the existing document account.
# Closed member identity is observed for both typed and unfamiliar arguments.
SOURCE_DESCRIPTION_SCAN_PASSES = 19
SOURCE_SCOPE_ARGUMENT_WORK_PER_CHAR = 8

# A new explicit actor starts an independent assertion even after a comma.
# Subordinate audit test descriptions do not manufacture a company event.
_ASSERTION_ACTOR = re.compile(
    r"[,，]\s*(?:(?:and|but)\s+)?(?=(?:公司|本公司|集团|本集团|我们|"
    r"the company\b|the group\b|our company\b|we\b))", re.I)

_DESCRIPTION_OBJECT = re.compile(r"云产品|服务器|服务|软件|平台|产品|设备|解决方案|工作负载|"
    r"\b(?:products?|services?|equipment|platforms?|software|workloads?)\b", re.I)
_MEMBERSHIP_FINANCIAL_HEAD = re.compile(
    r"成本|费用|收入|利润|资产|负债|毛利|"
    r"会计和内部控制系统|\baccounting\s+and\s+internal\s+control\s+systems?\b|"
    r"\b(?:costs?|expenses?|revenues?|profits?|income|assets?|liabilit\w*)\b", re.I)
_ARGUMENT_PURPOSE = re.compile(r"\b(?:to|in order to|so as to)\s+[a-z]+\b|"
                               r"(?:以便|从而|来)(?:降低|减少|提高|提升)", re.I)
_DESCRIPTION_SENTENCES = re.compile(r"[。！？；;]|(?<=[.!?])\s+")
_DESCRIPTION_PARTS = re.compile(r"(?<!\d)[,，]|[,，](?!\d)|\b(?:and|but|while|whereas)\s+(?=we\b|the company\b)", re.I)
STATE_HEAD_PATTERN = re.compile(r"\b(?:projects?|plants?|factor(?:y|ies)|facilit(?:y|ies)|qualification|validation|certification)\b|项目|工厂|基地|生产设施|制造设施|厂房|生产线", re.I)
_EN_HEAD_TAIL = r"(?:\s+(?:coverage|scope|portfolio|range|lineup|suite|family|editions?|versions?|configurations?|launch|rollout|delivery|deployment|release)){0,3}\s*(?:,\s*)?\s+"
_EN_AUX = r"(?P<aux>(?:(?:is|are|was|were|can|may|will|would|could|has|have|had|been|be|not|also|currently|already|still|widely|further|now)\s+){0,8})"
_EN_FUNCTION = re.compile(_EN_HEAD_TAIL + _EN_AUX +
    r"(?P<verb>provid\w*|offer\w*|suppl\w*|support\w*|rout\w*|process\w*|deliver\w*|manufactur\w*|"
    r"includ\w*|compris\w*|forms?|cover\w*|serves?|uses?|produc\w*|identif\w*|utili[sz]\w*|launch\w*|releas\w*|introduc\w*|deploy\w*)"
    r"\b\s+(?P<target>[^,。;!?]{1,160})", re.I)
_EN_PASSIVE_USE = re.compile(_EN_HEAD_TAIL + _EN_AUX +
    r"(?P<verb>used|utili[sz]ed|deployed)\s+(?:by|for|to|in)\s+(?P<target>[^,。;!?]{1,160})", re.I)
_EN_CONSTRAINT = re.compile(_EN_HEAD_TAIL + _EN_AUX +
    r"(?P<verb>subject to|dependent on|exposed to)\s+(?P<target>[^,。;!?]{1,160})", re.I)
_EN_DESCRIPTION = re.compile(_EN_HEAD_TAIL + _EN_AUX +
    r"(?P<verb>for|comes? in|available in|offered in)\s+(?P<target>[^,。;!?]{1,160})", re.I)
_EN_COPULA = re.compile(r"\b(?:is|are|was|were|be|been)\b",re.I)
_EN_STATE = re.compile(_EN_HEAD_TAIL + _EN_AUX +
    r"(?P<verb>(?:is|are|remains?)\s+(?:in|under)|remains?|expand\w*|enter\w*|start\w*|complet\w*|finish\w*|began|begin\w*)"
    r"\s+(?P<target>[^,。;!?]{1,100})", re.I)
_EN_PLAN = re.compile(_EN_HEAD_TAIL + r"(?:is|are|remains?)\s+(?:planned|scheduled|expected)\s+"
    r"(?:for|in|during|before|after)\s+(?P<target>[^,。;!?]{1,100})", re.I)
_STATE_TARGET = re.compile(r"\b(?:qualification|validation|certification|production|delivery|development|construction|"
    r"commercialization|pending|regions?|markets?)\b|认证|验证|生产|交付|研发|地区|市场", re.I)
_CN_HEAD_TAIL = (r"(?:的|范围|组合|系列|产品线|覆盖范围|业务|功能){0,3}\s*"
    r"(?:[A-Za-z][A-Za-z0-9.-]{0,15}(?:(?:及|和|与|、|/)[A-Za-z][A-Za-z0-9.-]{0,15}){0,5})?\s*(?:[,，]\s*)?")
_CN_AUX = r"(?P<aux>(?:已经|正在|尚未|持续|继续|计划|预计|可以|能够|主要|正式|亦|已|将|正|可|能|未){0,6})"
_CN_PROVISION_BRIDGE = r"(?:(?:由|通过|经由)[^,，。;!?]{1,35}?(?=提供|供应|交付|制造|路由|处理|组装))?"
_CN_FUNCTION = re.compile(_CN_HEAD_TAIL + _CN_AUX + _CN_PROVISION_BRIDGE +
    r"(?P<verb>用于|用作|作为|支持|提供|覆盖|涵盖|包括|包含|供应|制造|设计|交付|处理|识别|连接|面向|应用于|路由|组装)"
    r"(?P<target>[^,，。;!?]{1,160})")
_CN_STATE = re.compile(_CN_HEAD_TAIL + _CN_AUX +
    r"(?P<verb>进入|处于|开展|推进|进行|完成|启动|投入)?(?:客户)?(?P<target>认证|验证|试产|量产|生产|建设|投产|运行|运营|发布|上线)")
_PROVISION_EN = re.compile(r"\b(?:provid\w*|offer\w*|suppl\w*|manufactur\w*|design\w*|deliver\w*|"
    r"hir\w*|employ\w*|recruit\w*|launch\w*|releas\w*|introduc\w*|deploy\w*|acquir\w*|commission\w*|open\w*|expand\w*|sells?|sold)\b", re.I)
_PROVISION_CN = re.compile(r"提供|供应|制造|设计|打造|交付|聘用|招聘|招募|收购|收購|建设|建造|搭建|定制")
_PROVISION_ACTOR_EN = re.compile(
    r"\s*(?:(?i:we|(?:the|our|this)\s+(?:company|group|team|supplier|partner|bank))|"
    r"[A-Z][A-Za-z0-9&.-]*(?:\s+[A-Z][A-Za-z0-9&.-]*){0,4})"
    r"(?:\s+(?i:already|also|now|currently|still|will|can|may|have|has|had|"
    r"continue\s+to|continues\s+to|continued\s+to)){0,8}"
    r"(?:\s+(?i:using|through|via|based\s+on)\s+[^,。;!?]{1,70})?"
    r"(?:\s+[a-z][\w-]*(?:\s+[a-z][\w-]*){0,9}\s+(?:and|but))?\s*")
_PROVISION_ACTOR_CN = re.compile(
    r"\s*(?:未来|今后)?(?:我们|本公司|公司|本集团|集团|企业|供应商|厂商|团队)"
    r"(?:已经|正在|持续|继续|计划|预计|主要|还|已|将|正){0,6}"
    r"(?:(?:能够|可以|能)?(?:及时)?(?:响应|回应)(?:并|及|和))?"
    r"(?:(?:凭借|基于|通过|采用|向|为|在)[^,，。;!?]{1,70})?\s*")
_RESOURCE_OBJECT = re.compile(r"\b(?:engineers|researchers|technical staff|research staff)\b|研发人员|工程师|研究人员", re.I)
_ACTOR_PHASE = re.compile(r"^(?:本公司|公司|本集团|集团|我们|企业)[^,，。;!?]{0,32}"
    r"(?:推进|开展|进入|进行|完成)(?:客户|产品|设备)?(?:认证|验证|生产|量产)|"
    r"^(?:本公司|公司|本集团|集团|我们|企业)(?:目前|现时|仍|尚|已经|已|正在){0,4}"
    r"(?:处于|在)(?:客户|产品|设备)(?:认证|验证)(?:阶段|过程)")
_ACTOR_SCOPE = re.compile(r"^(?:本公司|公司|本集团|集团|我们|企业)(?:主要|已|正在|目前|尚未|不|未)?"
    r"(?:参与|从事|经营|涉及)(?P<target>[^,，。;!?]{1,60})")
_ENTITY_OPERATION = re.compile(
    r"(?:本公司|公司|本集团|集团|我们)(?:主要)?通过[^。;!?]{1,160}"
    r"(?:子公司|可变利益实体)[^。;!?]{0,80}(?:开展业务|进行(?:主要)?业务营运|进行(?:主要)?业务运营)|"
    r"\b(?:we|the (?:company|group))\s+(?:operate[sd]?|conduct\w* (?:our )?business)\s+"
    r"through\s+[^。;!?]{0,80}\b(?:subsidiaries|variable interest entities)\b", re.I)
_CONSTRAINT_STATUS = re.compile(
    r"^(?:(?:于|在)?报告期内[，,]?\s*)?(?:本公司|公司|本集团|集团|我们)"
    r"(?:目前|现时|并|亦|尚|仍|已|未|无|不|涉及|任何){1,7}"
    r"[^。;!?]{0,120}(?:诉讼|仲裁|申索)|"
    r"\b(?:we|the (?:company|group))\s+(?:is|are|was|were)\s+(?:not\s+)?"
    r"(?:involved in|subject to)\s+[^。;!?]{0,80}\b(?:litigation|arbitration|claims?)\b", re.I)
_AGENT_DERIVATION = re.compile(
    r"^(?:者|人员|人員|企业(?!级)|单位|机构|厂商|商(?=的|使|及|和|与|为|向|$))|"
    r"^(?:companies|enterprises|firms|manufacturers|vendors)\b|"
    r"^(?:company|enterprise|firm)(?=\s*(?:$|that\b|which\b))", re.I)

_COMPOSITION_FRAME_CN = (
    r"(?P<head>主要产品|主营业务|产品|服务|解决方案|下游客户|客户|下游)"
    r"(?:的(?:构成|组合|范围))?(?:主要|目前|通常)?\s*(?:[,，]\s*)?(?:为|是|包括|包含|涵盖|覆盖)")
_COMPOSITION_FRAME_EN = (
    r"\b(?P<head>products?|services?|solutions?|businesses|equipment|customers?|clients?)" + _EN_HEAD_TAIL +
    r"(?:(?:mainly|primarily|principally|currently)\s+)?"
    r"(?:are|is|include[sd]?|comprise[sd]?|cover(?:s|ed)?|consist(?:s)?\s+of)\s+")
_COMPOSITION_CN = re.compile(_COMPOSITION_FRAME_CN + r"(?P<target>[^。;!?]{1,160})")
_COMPOSITION_EN = re.compile(_COMPOSITION_FRAME_EN + r"(?P<target>[^。;!?]{1,160})", re.I)
# A fresh predicate after a comma ends a nominal list even without a new
# issuer pronoun. Reuse the exact frame grammar, not a second product lexicon.
_COMPOSITION_BOUNDARIES = (
    re.compile(r"[,，]\s*(?=" + _COMPOSITION_FRAME_CN + r")"),
    re.compile(r"[,，]\s*(?=" + _COMPOSITION_FRAME_EN + r")", re.I),
    re.compile(r"[,，]\s*(?=(?:现|目前)?已(?:经)?开发(?:了)?(?:超(?:过)?|逾|近|约)?\s*\d)"),
)
_CUSTOMER_HEAD = re.compile(r"^(?:下游客户|客户|下游|customers?|clients?)$", re.I)
_CUSTOMER_SCOPE_HEAD = re.compile(
    r"(?<![A-Za-z])" + _CUSTOMER_HEAD.pattern.removeprefix('^').removesuffix('$') + r"\s*$", re.I)
_PROSPECTIVE_SCOPE = re.compile(
    r"(?:目标|潜在|拟定|未来)(?:主要|重点|核心|重要|的){0,4}$|"
    r"\b(?:target|potential|prospective|future)\s+(?:[A-Za-z-]+\s+){0,3}$", re.I)
_SOLD_SCOPE = re.compile(r"(?:已(?:经)?销售|已(?:经)?出售)(?:的)?$")
_DEVELOPED_SCOPE = re.compile(
    r"(?:已(?:经)?开发(?:了)?(?:超(?:过)?|逾|近|约)?\s*\d+(?:\.\d+)?\s*(?:种|款|项)"
    r"(?P<cn>[^,，。;!?]{1,65})|"
    r"\b(?:have|has)\s+developed\s+(?:(?:over|more than|approximately)\s+)?"
    r"\d+(?:\.\d+)?\s+(?P<en>[^,。;!?]{1,65}))", re.I)
_DEVELOPED_POLICY_OBJECT = re.compile(r"会计政策|\baccounting polic(?:y|ies)\b", re.I)
_NOMINAL_MEMBER_SEPARATOR = re.compile(r"[,，、]|以及|及|和|与|與|\band\b|\bor\b", re.I)
_DEPENDENT_SUBJECT_PREFIX = re.compile(r"^(?:该|其|上述|这一|这些|有关|"
    r"this\b|that\b|these\b|those\b|their\b|its\b)", re.I)
_SUBJECT_MODIFIERS_ONLY = re.compile(
    r"(?:(?:已|已经|将|拟|正在|目前|现|未来|今后|主要|主营|核心|销售|出售|推出|的|于|年|月|日)|"
    r"\b(?:our|the|main|primary|principal|currently|already|will|in|during|for)\b|[\d\s,，.-])+", re.I)


def explicit_description_subject(text: str) -> bool:
    """A source's explicit nominal subject, without assigning entity/issuer type.

    This only supplies a statement boundary. Deictic/qualifier dependencies
    and factual use are still closed/prepared by the existing source session.
    """
    value = matching_reading_text(text)
    if _DEPENDENT_SUBJECT_PREFIX.match(value):
        return False
    for relation, subject_end in _description_subjects(value):
        prefix = value[:subject_end].strip()
        if prefix and _SUBJECT_MODIFIERS_ONLY.fullmatch(prefix) is None:
            return True
    return False
_LISTING_CONTEXT = re.compile(r"上市|发行|挂牌|招股|审核问询|"
    r"\b(?:IPO|listing review|listing application|public listing|securities offering|registration statement)\b", re.I)
_REGULATORY_RECEIPT = re.compile(
    r"(?P<action>收到|接获|接到|回复|答复|提交)(?:了)?[^,，。;!?]{0,48}?"
    r"审核问询(?:函|意见|问题)?(?!流程|程序|制度)")
_LISTING_PROCESS_STEP = re.compile(
    r"(?:申请|已|拟|将|正在)[^,，。;!?]{0,12}?"
    r"(?:中止|暂停|恢复|撤回|终止)(?:(?:上市|发行|挂牌)(?:申请)?)?(?:审核|审查|注册)|"
    r"\b(?:applied|applies|apply|requested|requests|will|plans? to|has|have)\s+[^,。;!?]{0,24}?"
    r"\b(?:suspend\w*|resum\w*|withdraw\w*)\b[^,。;!?]{0,24}?"
    r"\b(?:listing review|listing application|IPO review|registration statement)\b", re.I)
_REGULATORY_RECEIPT_EN = re.compile(
    r"\b(?P<action>received|receives|responded|responds|submitted|submits)\b[^,。;!?]{0,48}?"
    r"\b(?:listing|IPO|registration)[^,。;!?]{0,24}?\b(?:inquir\w*|questions?|comments?)\b", re.I)
_PROCESS_FORM_TAIL = re.compile(r"\s*(?:的)?(?:流程|说明|模板|程序|指南|条件)|"
                              r"\s+(?:procedure|template|definition|manual)\b", re.I)
_PROCESS_RULE_SUBJECT = re.compile(
    r"(?:流程|程序|模板|指南|规则|填报)(?:规定|要求|示例|说明|介绍|定义|是指|如下|描述|[:：])|"
    r"\b(?:procedure|process|template|definition|guidelines?|manuals?|instructions?|policy)"
    r"(?:\s*[:：]|\s+(?:to|for|of|is|states?|says?|examples?|describes?)\b)", re.I)
_NORMATIVE_CONSEQUENCE = re.compile(r"后\s*(?:应当|应|须|必须)|\b(?:should|must|shall)\b", re.I)
_COMPLETED_RECEIPT = re.compile(r"(?:已经|已)\s*$|\b(?:has|have|had)\s*$", re.I)
_ALPHA = re.compile(r"[^\W\d_]", re.UNICODE)
_OPERATING_IMPACT = re.compile(
    r"(?P<event>[^,，。;!?]{1,60}?)(?:未|不|没有|并未|已|已经)?对"
    r"(?P<subject>[^,，。;!?]{1,60}?)(?:的)?(?:生产经营|经营|业务|运营)"
    r"(?:构成|造成|产生|带来)[^,，。;!?]{0,12}?影响")
_OPERATING_IMPACT_EN = re.compile(
    r"(?P<event>[^,。;!?]{1,60}?)\s+(?:(?:did|does|do|has|have|had|will|would)\s+)?"
    r"(?:not\s+)?(?:materially\s+)?(?:affect\w*|impact\w*)\s+"
    r"(?P<subject>[^,。;!?]{1,60}?)\s+(?:operations|business)\b", re.I)


def _description_subjects(value: str):
    """One grammar inventory for factual roles and QA statement boundaries.

    The returned position identifies only the explicit source subject; it
    neither assigns that subject to the issuer nor upgrades event modality.
    """
    for grammar in (_COMPOSITION_CN, _COMPOSITION_EN):
        for match in grammar.finditer(value):
            yield match, match.start('head')
    for grammar in (_REGULATORY_RECEIPT, _REGULATORY_RECEIPT_EN):
        for match in grammar.finditer(value):
            yield match, match.start('action')
    for match in _LISTING_PROCESS_STEP.finditer(value):
        yield match, match.start()
    for grammar in (_OPERATING_IMPACT, _OPERATING_IMPACT_EN):
        for match in grammar.finditer(value):
            yield match, match.end('event')

# Closed abstract-argument grammar. Only a fully observed generic objective is
# negative evidence; an unfamiliar technical argument is never a stop word.
# These are compositional argument roles, not sentences, issuers or industries.
_ABSTRACT_EN_WORDS = frozenset((
    "a an the our their its we us and or of for to in across all various "
    "rich wide broad range high quality high-quality comprehensive diverse multiple types complementary "
    "product products service services platform platforms technology technical "
    "business businesses industry industries customer customers client clients "
    "development innovation transformation digital upgrade upgrading growth "
    "needs need demand demands engagement satisfaction value success benefits "
    "efficiency happiness joy excellence prosperity stakeholder stakeholders long-term "
    "basis foundation changing continuously continually improve improving "
    "support supporting meet meeting enable enabling aim aims aiming "
    "help helping enhance enhancing can could will would allow allows "
    "better evolving constantly is are be as capabilities ability "
    "software equipment workloads solutions solution provide provides provided "
    "support supports supported form forms formed seek seeks seeking sought"
).split())
_ABSTRACT_EN_TOKEN = re.compile(r"[a-z]+(?:-[a-z]+)*|[^\s.,:()]+", re.I)
_ABSTRACT_CN = re.compile(
    r"(?:我们|公司|本公司|集团|本集团|以|的|及|和|与|或|为|向|在|各|各个|各类|"
    r"所有|广大|丰富|广泛|优质|全面|多样|多类|配套|未来|将|更多|高质量|高質量|产品|服务|技术|平台|业务|行业|客户|需求|"
    r"发展|开发|创新|数字化|转型|升级|增长|基础|能力|价值|成功|利益|效益|繁荣|幸福|快乐|满意度|参与度|"
    r"不断|持续|变化|提升|提高|满足|支持|提供|作为|软件|设备|工作负载|解决方案|"
    r"助力|推动|促进|使|能够|可以|旨在|目标|是|"
    r"[\s.。:：,，、;；()（）])+")
_OBJECTIVE_PREDICATE = re.compile(
    r"旨在|目标|使我们|\b(?:aims?|aiming|enabl\w*|help\w*|(?:seek(?:s|ing)?|sought)(?=\s+to\b))\b", re.I)
_FUNCTION_ARGUMENT = re.compile(
    r"\b(?:process\w*|rout\w*|transactions?|maintenan\w*|repair\w*|diagnos\w*|"
    r"filter\w*|sterili[sz]\w*|assembl\w*|comput\w*|sequenc\w*|access|connect\w*|collateral)\b|"
    r"处理|维护|维修|诊断|过滤|消毒|装配|计算|接入|连接|抵押|质押", re.I)
_SPECIFIC_APPLICATION = re.compile(r"云(?:产品|服务)|基础设施|网络|"
    r"\b(?:cloud (?:products?|services?)|networks?|infrastructure)\b", re.I)
_FUNCTIONAL_OFFERING = re.compile(
    r"(?:管理|处理|维护|分析|计算|识别)(?:软件|平台|系统)\s*$|"
    r"\b(?:management|processing|maintenance|analytics?|computation|identification)\s+"
    r"(?:software|platforms?|systems?)\s*\.?$", re.I)
_WEAK_FUNCTION = re.compile(r"^(?:support\w*|provid\w*|offer\w*|includ\w*|compris\w*|forms?|"
                            r"suppl\w*|cover\w*|serves?|uses?|used|utili[sz]ed|deployed|for|subject to|dependent on|exposed to|"
                            r"作为|支持|提供|覆盖|涵盖|包括|包含|面向|用于|用作|应用于)$", re.I)
_GENERIC_STATE_PREDICATE = re.compile(
    r"^(?:am|is|are|was|were|be|been|being|has|have|had|是|有|具有)$", re.I)
# Generic operating scope classes, not industry/product identities. The head
# must govern the bounded argument; a PP about operations cannot turn a wish,
# financial balance or procedure into an operating scope.
_OPERATING_SCOPE_HEAD = re.compile(
    r"(?:工序|流程|作业|作業|工艺|工藝|功能|应用|應用|市场|市場|地区|地區|国家|國家)\s*$|"
    r"\b(?:operations?|workflows?|process(?:es)?|functions?|applications?|markets?|regions?|countries)\s*$", re.I)
_ARGUMENT_ADJUNCT = re.compile(r"\b(?:for|of|in|at|with|to|whose|which|that)\b", re.I)


def abstract_source_argument(value: str) -> bool:
    """Prove the whole local argument contains only abstract benefit roles."""
    if _ABSTRACT_CN.fullmatch(value):
        return True
    tokens = _ABSTRACT_EN_TOKEN.findall(value.casefold())
    return bool(tokens) and all(token in _ABSTRACT_EN_WORDS for token in tokens)


def generic_source_predicate(value: str) -> bool:
    """A generic function/state needs an argument proof, not merely syntax."""
    return bool(_WEAK_FUNCTION.fullmatch(value) or _GENERIC_STATE_PREDICATE.fullmatch(value))


def _operating_scope_argument(value: str) -> bool:
    head = _ARGUMENT_ADJUNCT.split(value, maxsplit=1)[0].strip(' \t\r\n.。!?;；')
    return bool(_OPERATING_SCOPE_HEAD.search(head) and not _MEMBERSHIP_FINANCIAL_HEAD.search(head))


def _customer_scope_argument(value: str) -> bool:
    head = _ARGUMENT_ADJUNCT.split(value, maxsplit=1)[0].strip(' \t\r\n.。!?;；')
    # Reuse the customer noun class, not an industry/recipient-name list.
    return _CUSTOMER_SCOPE_HEAD.search(head) is not None


def _nominal_member_identity(value: str) -> bool:
    """A member is a named argument, not a dangling link or another assertion.

    Reuse source subject/predicate grammar rather than guessing an issuer from
    capitalization. Attributive qualifiers can precede a member; a separate
    noun before a predicate cannot donate that clause as a catalogue identity.
    This proves a boundary only, never the predicate's truth or stage.
    """
    if value.rstrip().endswith(('...', '…')):
        return False
    value = value.strip(' \t\r\n.。!?？！;；')
    if (not any(character.isalpha() for character in value)
            or abstract_source_argument(value)
            or source_grammar.SUBJECT_TAIL.search(value)):
        return False
    for grammar in (source_grammar.EN_AUX_BOUNDARY, source_grammar.CN_TOPIC_BOUNDARY,
                    source_grammar.MODIFIER_TOKENS):
        for predicate in grammar.finditer(value):
            subject = value[:predicate.start()].strip()
            if (subject and value[predicate.end():].strip()
                    and source_grammar.SUBJECT_TAIL.fullmatch(subject) is None):
                return False
    return True


def source_nominal_members(value: str) -> tuple[str, ...]:
    """Closed source-declared member names, without guessing their industry.

    This observes the information carried by the declaration, not whether
    the names identify verified products, issuers or achieved events.
    Empty/dangling members and a fresh assertion cannot complete a roster.
    """
    members = tuple(part.strip() for part in _NOMINAL_MEMBER_SEPARATOR.split(value))
    return members if len(members) >= 2 and all(map(_nominal_member_identity, members)) else ()


def _argument_payload(value: str, *, concrete_action: bool = False,
                      complete: bool = True) -> bool | None:
    if not complete:
        return None
    if concrete_action:
        return True
    if abstract_source_argument(value):
        return False
    # Positive proof is independent of failure to match the abstract grammar:
    # an actual operation, typed offering, or explicit application/function.
    concrete_head = any(kind not in {"product", "platform", "solution", "service", "system"}
                        for _, _, kind in product_head_spans(value))
    financial = tuple(_MEMBERSHIP_FINANCIAL_HEAD.finditer(value))
    # Lease-liability/stock-incentive management SOFTWARE is an offering; a
    # technical modifier cannot reverse a governing financial noun head.
    financial_offering = bool(financial and _DESCRIPTION_OBJECT.search(value, financial[-1].end()))
    if (concrete_head or financial_offering or _FUNCTIONAL_OFFERING.search(value) or _FUNCTION_ARGUMENT.search(value)
            or _SPECIFIC_APPLICATION.search(value)):
        return True
    return None


def source_argument_payload(value: str) -> bool | None:
    """Positive argument semantics shared by source roles and scoped goals."""
    observed = _argument_payload(value)
    if observed is None:
        value = value.strip(' \t\r\n.。!?;；')
        if any(match.end() == len(value) for match in STATE_HEAD_PATTERN.finditer(value)):
            return True
    return observed


def _declared_member_class(value: str) -> bool:
    """A closed catalogue may name an existing concrete offering class.

    This is classification of a supplied product range, not a functional
    benefit or event. Broad product/service/platform/solution placeholders do
    not identify a member class merely through an unfamiliar adjective.
    """
    value = value.rstrip(' \t\r\n.。!?;；')
    return any(end == len(value) and kind not in {'product', 'platform', 'solution', 'service'}
               for _start, end, kind in product_head_spans(value))


def _argument_closed(value: str, end: int) -> bool:
    # Do not copy/rescan a potentially huge unread suffix for every head.
    return len(value)-end <= 8 and not value[end:].strip(" .。!?；;，,\t\r\n")


def _source_clauses(value: str, *, descriptions: bool = True):
    for sentence in _DESCRIPTION_SENTENCES.split(value):
        # A rule's object can precede a comma and its measurement predicate
        # follow it. Purpose retains that assertion; descriptive proofs use
        # smaller clauses so unrelated heads cannot donate a predicate.
        # A complete composition frame owns its bounded comma-separated
        # nominal list. Splitting that list before reading its predicate loses
        # unfamiliar member identities; explicit new actors still end it.
        protected = []
        if descriptions:
            for composition in sorted((*_COMPOSITION_CN.finditer(sentence),
                                       *_COMPOSITION_EN.finditer(sentence)),key=lambda match:match.start()):
                start,end = composition.span('target')
                actor = _ASSERTION_ACTOR.search(sentence,start,end)
                boundaries = [match.start() for grammar in _COMPOSITION_BOUNDARIES
                              if (match := grammar.search(sentence,start,end)) is not None]
                protected.append((start,min(end,actor.start() if actor else end,*boundaries)))
        cuts = (_DESCRIPTION_PARTS if descriptions else _ASSERTION_ACTOR).finditer(sentence)
        parts = []
        offset = 0
        protection = 0
        for cut in cuts:
            while protection < len(protected) and protected[protection][1] <= cut.start():
                protection += 1
            if (protection < len(protected) and protected[protection][0] <= cut.start()
                    < protected[protection][1]):
                continue
            parts.append(sentence[offset:cut.start()])
            offset = cut.end()
        parts.append(sentence[offset:])
        pending = None
        for clause in parts:
            clause = clause.strip()
            if not clause:
                continue
            if not descriptions:
                yield clause
                continue
            if pending is not None:
                # A bare supplied function can govern the immediately preceding
                # product head across its comma. A new subject cannot do so.
                cn = _CN_FUNCTION.match(clause)
                en = _EN_FUNCTION.match(' '+clause)
                bare = bool(cn and cn.start('verb') == 0 or en and en.start('verb') == 1)
                if bare and any(head.end() == len(pending) for head in _DESCRIPTION_OBJECT.finditer(pending)):
                    yield pending + ', ' + clause
                    pending = None
                    continue
                yield pending
            pending = clause
        if pending is not None:
            yield pending


def _description_payload(value: str) -> bool:
    if not any(character.isalpha() for character in value):
        return False
    # A technical modifier cannot turn a financial noun head into an offering.
    # A purpose adjunct is not the governing object: routing workloads to
    # reduce costs remains a function, while service costs remain an account.
    purpose = _ARGUMENT_PURPOSE.search(value)
    argument = value[:purpose.start()] if purpose else value
    # A post-nominal complement cannot reverse its governing account head:
    # financial statements of software are statements, while cash-flow
    # management software is still software. Aliases share the table owner.
    nominal = re.split(r"\b(?:of|for)\b", argument, maxsplit=1, flags=re.I)[0].strip()
    if accounting_field(nominal):
        offerings = tuple(_DESCRIPTION_OBJECT.finditer(nominal))
        if not offerings or nominal[offerings[-1].end():].strip(' .。'):
            return False
    financial = tuple(_MEMBERSHIP_FINANCIAL_HEAD.finditer(argument))
    return not financial or bool(_DESCRIPTION_OBJECT.search(argument, financial[-1].end()))


@dataclass(frozen=True)
class _DescriptionProof:
    independent: bool | None
    witness: str
    descriptive_only: bool = False
    material_scope: bool = False
    source_scope: bool = False


@dataclass(frozen=True)
class _ScopeArgumentObservation:
    operating: bool
    customer: bool
    member_class: bool
    incentive: bool


def _scope_argument_observation(value: str, cache: dict[str, _ScopeArgumentObservation], *,
                                work_budget: WorkBudget | None) -> _ScopeArgumentObservation:
    if value not in cache:
        if work_budget is not None:
            work_budget.charge(SOURCE_SCOPE_ARGUMENT_WORK_PER_CHAR * len(value) + 1)
        cache[value] = _ScopeArgumentObservation(_operating_scope_argument(value),
            _customer_scope_argument(value), _declared_member_class(value), bool(_AWARD_HEAD.search(value)))
    return cache[value]


def _source_process_proofs(value: str) -> Iterator[_DescriptionProof]:
    """Source assertions about a typed process/impact, not state conversions.

    A received inquiry, a suspension application and a conditional restart
    remain distinct original statements. This observation never produces a
    production halt, issuer attribution or a completed listing/restart event.
    """
    if source_grammar.DEFINITION.search(value):
        return
    # Observe prefixes once. Scanning value[:step.start()] for each repeated
    # event would be quadratic while the document account reserves linear work.
    alpha = _ALPHA.search(value)
    rule = _PROCESS_RULE_SUBJECT.search(value)
    normative = _NORMATIVE_CONSEQUENCE.search(value)
    rule_start = rule.start() if rule else len(value)
    for received in (*_REGULATORY_RECEIPT.finditer(value), *_REGULATORY_RECEIPT_EN.finditer(value)):
        start = received.start('action')
        is_rule = bool(normative and normative.start() >= received.end()
                       and _COMPLETED_RECEIPT.search(value[max(0,start-12):start]) is None)
        if alpha and alpha.start() < start < rule_start and not is_rule:
            yield _DescriptionProof(True, value)
    if _LISTING_CONTEXT.search(value):
        for step in _LISTING_PROCESS_STEP.finditer(value):
            if (_PROCESS_FORM_TAIL.match(value, step.end()) is None
                    and step.start() < rule_start
                    and (alpha and alpha.start() < step.start()
                         or value.startswith(('已','将','拟','正在')))):
                yield _DescriptionProof(True, value)
    for grammar in (_OPERATING_IMPACT, _OPERATING_IMPACT_EN):
        for impact in grammar.finditer(value):
            # Costs may cause a business impact. This predicate's governing
            # target is explicitly operations/business, not the event's
            # financial modifier. Impact on statements/accounts never matches.
            yield _DescriptionProof(True, value)


_UNSPECIFIED_VARIANTS = re.compile(
    r"(?:(?:several|multiple|various|different)\s+)+(?:editions?|versions?|configurations?)\.?", re.I)


def _rule_is_function_argument(value: str, rule_start: int) -> bool:
    """A real head/predicate governs the rule text, rather than a title noun."""
    for head in _DESCRIPTION_OBJECT.finditer(value,0,rule_start):
        tail = value[head.end():head.end()+160]
        cn = _CN_FUNCTION.match(tail)
        if cn and head.end()+cn.start('verb') < rule_start:
            return True
        en = _EN_FUNCTION.match(tail)
        if (en and head.end()+en.start('verb') < rule_start
                and (en['aux'] or head.group().casefold().endswith('s')
                     or en['verb'].casefold().endswith(('s','ed')))):
            return True
    return False


def _clause_description_proofs(value: str, *, work_budget: WorkBudget | None = None,
        scope_cache: dict[str, _ScopeArgumentObservation] | None = None) -> Iterator[_DescriptionProof]:
    en_matches: dict[tuple[int, re.Pattern[str]], re.Match[str] | None] = {}
    scope_cache = scope_cache if scope_cache is not None else {}
    provision_cache: dict[tuple[str, str], bool] = {}

    def scope_roles(target: str) -> _ScopeArgumentObservation:
        return _scope_argument_observation(target, scope_cache, work_budget=work_budget)

    def directed_provision(subject: str, target: str) -> bool:
        key = subject, target
        if key not in provision_cache:
            if work_budget is not None:
                work_budget.charge(2 * (len(subject) + len(target)) + 1)
            provision_cache[key] = bool(re.search(r'向|为', subject)
                                        or re.search(r'\b(?:to|for)\b', target, re.I))
        return provision_cache[key]

    def en_match(grammar: re.Pattern[str], head_end: int) -> re.Match[str] | None:
        key = head_end, grammar
        if key not in en_matches:
            en_matches[key] = grammar.match(value[head_end:head_end + 160])
        return en_matches[key]

    rule = _PROCESS_RULE_SUBJECT.search(value)
    if rule and not _rule_is_function_argument(value,rule.start()):
        # A governing template/procedure owns all its quoted examples. A real
        # product that processes such templates has its own earlier predicate.
        return
    if not (source_grammar.INTERROGATIVE_OPERATOR.search(value)
            or source_grammar.INTERROGATIVE_MARKER.search(value)):
        yield from _source_process_proofs(value)
        if _CUSTOMER_PRICING.search(value):
            # A source's explicit customer-pricing restriction is descriptive
            # commercial content, not proof of a completed production event.
            yield _DescriptionProof(True, value, descriptive_only=True, material_scope=True)
        for developed in _DEVELOPED_SCOPE.finditer(value):
            target = developed['cn'] or developed['en']
            policy_object = _DEVELOPED_POLICY_OBJECT.search(target)
            if (_description_payload(target) and not abstract_source_argument(target)
                    and (not policy_object or _DESCRIPTION_OBJECT.search(target,policy_object.end()))
                    and _argument_closed(value, developed.end())):
                yield _DescriptionProof(True, value)
        for relation in (*_COMPOSITION_CN.finditer(value), *_COMPOSITION_EN.finditer(value)):
            if relation.re is _COMPOSITION_EN:
                # A copula followed by an already recognized passive/state
                # predicate is not a nominal catalogue. Reuse those exact
                # matches later instead of rescanning the head's bounded tail.
                end = relation.end('head')
                function = en_match(_EN_FUNCTION, end)
                if ((function and _EN_COPULA.search(function['aux'])) or any(
                        en_match(grammar, end) for grammar in (
                            _EN_PASSIVE_USE, _EN_CONSTRAINT, _EN_STATE, _EN_PLAN, _EN_DESCRIPTION))):
                    continue
            target = relation['target'].strip()
            if not _description_payload(target):
                continue
            closed = _argument_closed(value, relation.end('target'))
            payload = _argument_payload(target, complete=closed)
            source_scope = bool(closed and (scope_roles(target).member_class or scope_roles(target).operating))
            member_identity = False
            if payload is not False and closed:
                # The source explicitly declares a product/customer class.
                # A closed enumeration supplies member identity, independently
                # of capitalization or the argument's unknown entity type.
                members = source_nominal_members(target)
                if members:
                    member_identity = True
                    if payload is None:
                        payload = True
            prefix = value[max(0, relation.start('head')-45):relation.start('head')]
            # A customer class, sold range or explicit closed member list is a
            # business scope, not an expansion/manufacturing event. Membership
            # owns both "includes" and "covers" instead of letting the weaker
            # function view discard unknown service members. Targets remain
            # prospective descriptions. No issuer/product vocabulary.
            observed_scope = bool(closed and not _PROSPECTIVE_SCOPE.search(prefix)
                and (member_identity or _CUSTOMER_HEAD.fullmatch(relation['head']) or _SOLD_SCOPE.search(prefix)))
            source_scope |= bool(observed_scope and _CUSTOMER_HEAD.fullmatch(relation['head']))
            if observed_scope and payload is None and not abstract_source_argument(target):
                payload = True
            yield _DescriptionProof(payload, value, descriptive_only=True,
                                    material_scope=observed_scope, source_scope=source_scope)
    # One clause-local index supplies both head-first descriptions and
    # actor/action-first objects. Resource heads remain object-only here.
    heads = {(match.start(), match.end()): True for match in _DESCRIPTION_OBJECT.finditer(value)}
    heads.update({(start, end): True for start, end, _ in product_head_spans(value)})
    heads.update({(match.start(), match.end()): True for match in STATE_HEAD_PATTERN.finditer(value)})
    for resource_head in _RESOURCE_OBJECT.finditer(value):
        heads.setdefault((resource_head.start(),resource_head.end()),False)
    ordered_heads=sorted(heads)
    for start, end in ordered_heads:
        if not heads[start,end]:
            continue
        # Only a bounded tail attached to this head is inspected. An earlier
        # noun cannot donate itself to a later clause's stage or predicate.
        tail = value[end:end + 160]
        description = en_match(_EN_DESCRIPTION, end)
        if description is not None:
            # 'product for ...' and 'product offered in ...' are NP modifiers.
            # Copular predicates or finite 'comes in' form an assertion; a
            # reduced relative must not fall through as a bare function verb.
            if (_description_payload(description['target'])
                    and (description['verb'].casefold().startswith('come')
                         or _EN_COPULA.search(description['aux']))):
                yield _DescriptionProof(_argument_payload(description['target'],
                    concrete_action=description['verb'].casefold() != 'for',
                    complete=_argument_closed(value, end+description.end('target'))), value,
                    bool(_UNSPECIFIED_VARIANTS.fullmatch(description['target'].strip())))
            continue
        for grammar in (_EN_FUNCTION, _EN_PASSIVE_USE, _EN_CONSTRAINT, _EN_STATE, _EN_PLAN):
            match = en_match(grammar, end)
            if match is None or not _description_payload(match['target']):
                continue
            if grammar is _EN_STATE and not _STATE_TARGET.search(match['target']):
                continue
            if grammar is _EN_PASSIVE_USE and not match['aux'].strip():
                continue
            if grammar is _EN_CONSTRAINT and not _EN_COPULA.search(match['aux']):
                continue
            if grammar is _EN_FUNCTION:
                if _AGENT_DERIVATION.match(match['target']):
                    continue
                verb, head = match['verb'].casefold(), value[start:end].casefold()
                if not match['aux'] and not head.endswith('s') and not verb.endswith(('s', 'ed')):
                    continue
            yield _DescriptionProof(_argument_payload(match['target'],
                concrete_action=not _WEAK_FUNCTION.fullmatch(match.groupdict().get('verb', 'for')),
                complete=_argument_closed(value, end+match.end('target'))), value,
                source_scope=bool(grammar is _EN_PLAN or (
                    _argument_closed(value, end+match.end('target')) and (
                        scope_roles(match['target']).operating or scope_roles(match['target']).customer
                        or scope_roles(match['target']).incentive
                        or grammar is _EN_PASSIVE_USE and _EN_COPULA.search(match['aux']) or (
                            grammar is _EN_FUNCTION and _EN_COPULA.search(match['aux'])
                            and match['verb'].casefold().startswith(('provid', 'offer', 'suppl'))
                            and (recipient := re.match(r'\s*to\s+(.+)', match['target'], re.I))
                            and _nominal_member_identity(recipient[1]))))))
        match = _CN_FUNCTION.match(tail)
        if (match is not None and not _AGENT_DERIVATION.match(match['target'])
                and _description_payload(match['target'])):
            yield _DescriptionProof(_argument_payload(match['target'],
                concrete_action=not _WEAK_FUNCTION.fullmatch(match['verb']),
                complete=_argument_closed(value, end+match.end('target'))), value,
                source_scope=bool(
                    _argument_closed(value, end+match.end('target')) and (
                        scope_roles(match['target']).operating or scope_roles(match['target']).customer
                        or scope_roles(match['target']).incentive)))
        match = _CN_STATE.match(tail)
        if match is not None and (match['aux'] or match['verb']):
            yield _DescriptionProof(True, value)
    if _ACTOR_PHASE.search(value):
        yield _DescriptionProof(True, value)
    scope=_ACTOR_SCOPE.match(value)
    if scope is not None and (product_head_spans(scope['target']) or STATE_HEAD_PATTERN.search(scope['target'])
                              or _DESCRIPTION_OBJECT.search(scope['target'])):
        yield _DescriptionProof(_argument_payload(scope['target'],
            complete=_argument_closed(value, scope.end('target'))), value)
    if _ENTITY_OPERATION.search(value) or _CONSTRAINT_STATUS.search(value):
        yield _DescriptionProof(True, value)
    # Provision/hiring may name the operating object after its verb. There
    # still must be an actual subject before that verb in this same clause.
    for predicate in (*_PROVISION_EN.finditer(value), *_PROVISION_CN.finditer(value)):
        if predicate.start() > 100:
            continue
        subject = value[:predicate.start()]
        target_end=min(len(value),predicate.end()+160)
        target = value[predicate.end():target_end]
        index=bisect_left(ordered_heads,(predicate.end(),-1))
        if ((_PROVISION_ACTOR_EN.fullmatch(subject) or _PROVISION_ACTOR_CN.fullmatch(subject))
                and _description_payload(target)
                and index<len(ordered_heads) and ordered_heads[index][1]<=target_end):
            yield _DescriptionProof(_argument_payload(target,
                concrete_action=not _WEAK_FUNCTION.fullmatch(predicate.group()),
                complete=_argument_closed(value, target_end)), value, source_scope=bool(
                    _argument_closed(value, target_end) and (
                        directed_provision(subject, target))))


def _clause_description(value: str) -> bool:
    return next(_clause_description_proofs(value), None) is not None


def descriptive_operating_relation(text: str, *, prepared: SourceAssertionRoles | None = None,
                                  include_source_descriptions: bool = True) -> bool:
    """Same-clause subject/head--predicate--function proof, never a stage label."""
    roles = prepared if prepared is not None else prepare_source_assertions(text)
    if include_source_descriptions:
        return roles.operating
    return roles.bound_operating or any(clause.operating and clause.function_or_event
                                       and not clause.rule_purpose for clause in roles.clauses)


# These are grammatical head/predicate roles, not a list of filing locations.
# Rule objects do not become product objects just because an actor or a plan
# verb also occurs in the same sentence. Customer-facing product modifiers,
# in contrast, are governed by a real provision/function predicate above.
_REPORTING_HEAD = re.compile(r"财务报表|财务资料|财务信息|財務報表|財務資料|財務信息|"
    r"\b(?:financial statements?|financial information|financial reporting)\b",re.I)
_REPORTING_ACTION = re.compile(r"编制|編製|编製|编报|假设|假設|持续经营基|持續經營基|"
    r"\b(?:prepar\w*|assum\w*|going.concern)\b",re.I)
_STANDARD_HEAD = re.compile(r"会计准则|會計準則|会计规则|财务报告准则|財務報告準則|\b(?:ASC\s*\d+|IFRS\s*\d+|accounting (?:standards?|rules?))\b",re.I)
_STANDARD_ACTION = re.compile(r"采用|採用|对账|對賬|調節|调节|要求|计量|重述|\b(?:adopt\w*|reconcil\w*|requir\w*|valu\w*|restate\w*)\b",re.I)
_REPORT_FIGURE_BASIS = re.compile(
    r"\b(?:per[- ]share figures?|figures?\s+for\s+(?:the\s+)?(?:Class|[A-Z]\s+shares))\b|"
    r"每股(?:数据|数字|数值|指标)|股类.{0,12}(?:换算|口径)", re.I)
_REPORT_FIGURE_RELATION = re.compile(r"\b(?:appl\w*|refer\w*|represent\w*|are|is|shown)\b|适用|指|换算|为",re.I)
_TABLE_INTRODUCTION = re.compile(
    r"^\s*(?:here\s+(?:are|is)|(?:the\s+)?following\s+table|below\s+(?:are|is))"
    r"[^。.!?;]{0,100}\b(?:figures?|data|tables?|operations)\b[^。.!?;]{0,40}[:：]\s*$|"
    r"^\s*(?:以下|下表|下列).{0,70}(?:数据|数字|指标|情况|经营).{0,20}[:：]\s*$",re.I)
_CUSTOMER_PRICING = re.compile(
    r"(?=[^。;!?]{0,120}(?:客户|订单|急单))[^。;!?]{1,100}"
    r"(?:不会|不再|并未|从不)[^。;!?]{0,45}(?:提价|加价|提高[^。;!?]{0,12}价格)|"
    r"\b(?:(?:does?|will|would|did)\s+not|never)\b[^。;!?]{0,30}"
    r"\b(?:increase|raise)\s+(?:customer\s+)?prices?\b[^。;!?]{0,80}"
    r"\b(?:customer\s+orders?|urgent\s+orders?)\b",re.I)


_AUDIT_STATUS_DISCLOSURE = re.compile(
    r"(?:财务(?:报表|数据|资料|信息)|(?:本|该)(?:半年度|中期|季度|年度)?报告)"
    r"\s*(?:尚未|未经|未予|未作)\s*(?:外部|独立)?审计$|"
    r"\b(?:financial (?:statements?|information|results|data)|(?:this|the) (?:interim |quarterly |annual )?report)\b"
    r"[^.;!?]{0,90}\b(?:(?:is|are|was|were)\s+(?:unaudited|not audited)|"
    r"(?:has|have) not been audited)$", re.I)
_MEETING_ATTENDANCE_DISCLOSURE = re.compile(
    r"(?:董事|监事)\s*(?:均)?\s*(?:出席|参加)(?:了|本次|此次)?\s*(?:董事会|监事会)?会议$|"
    r"\b(?:directors?|board members?)\b\s+(?:all )?(?:attended|were present at)\s+"
    r"(?:the |a )?(?:(?:board )?meeting|meeting of the board(?: of directors)?)$", re.I)
_FORWARD_STATEMENT_DISCLAIMER = re.compile(
    r"(?:本|该)报告(?:中)?(?:的|所(?:涉及|载|述|披露)的)?"
    r"(?:(?:未来计划|发展战略|经营目标)(?:[、，,]\s*|(?=等)))*"
    r"(?:等)?前瞻性(?:陈述|描述)\s*(?:不构成|并非|不代表)"
    r"(?:(?:本)?公司对(?:投资者|股东)的|任何|实质性?)?(?:承诺|保证)"
    r"(?:[，,]\s*敬请[^。；;!?]{0,24})?$|"
    r"\bforward[- ]looking statements?\b"
    r"(?:\s+(?:(?:contained|included|made) )?in (?:this|the) (?:report|release|filing))?\s+"
    r"(?:do not constitute|are not|should not be construed as)\s+(?:a\s+)?"
    r"(?:commitments?|promises?|guarantees?)(?:\s+(?:to|of)\s+[^.;!?]{1,32})?$", re.I)
_DISCLOSURE_ROSTER_HEADER = re.compile(
    r"^(?:董事[会會]秘[书書]\s*[证證]券事[务務]代表\s*姓名|"
    r"股票[种種][类類]\s*股票上市交易所\s*股票[简簡][称稱]\s*股票代[码碼]|"
    r"company secretary\s+securities representative\s+name\b|"
    r"(?:share class|class of securities?)\s+(?:trading symbol|ticker)\s+(?:exchange|name of exchange)\b)", re.I)


def source_reporting_purpose(text: str) -> str:
    """Shared reporting governor/basis role, not a financial-word blacklist."""
    if _DISCLOSURE_ROSTER_HEADER.match(text.lstrip()):
        return 'reporting_definition'
    head = _STANDARD_HEAD.search(text)
    if head and _STANDARD_ACTION.search(text, head.end()):
        return 'accounting_policy'
    if (_REPORT_FIGURE_BASIS.search(text) and _REPORT_FIGURE_RELATION.search(text)
            or _TABLE_INTRODUCTION.fullmatch(text)):
        return 'reporting_definition'
    # A complete statement about the disclosure itself is reporting context.
    statement = text.rstrip(' \t\r\n.。!?？！;；')
    if any(pattern.search(statement) for pattern in (
        _AUDIT_STATUS_DISCLOSURE, _MEETING_ATTENDANCE_DISCLOSURE, _FORWARD_STATEMENT_DISCLAIMER,
    )):
        return 'reporting_definition'
    return ''
_AWARD_HEAD = re.compile(r"奖励|獎勵|购股权|購股權|股权激励|股權激勵|股份支付|\b(?:share awards?|employee share options?|share.based compensation)\b",re.I)
_AWARD_RULE = re.compile(r"授出|归属|歸屬|限额|限額|旨在|股东.{0,15}批准|股東.{0,15}批准|"
    r"\b(?:grant\w*|vest\w*|limits?|approval|conditions?|schemes?|aims?)\b",re.I)
_AUDIT_HEAD = re.compile(r"审计|審計|鉴证|鑒證|会计师事务所|會計師事務所|\b(?:auditors?|audit|assurance)\b",re.I)
_AUDIT_ACTION = re.compile(r"涉及|范围|範圍|意见|意見|结论|結論|\b(?:involv\w*|scope|opinions?|conclusions?|procedures?|tested)\b",re.I)
_METATEXT_HEAD = re.compile(r"前瞻性.{0,4}(?:陈述|陳述)|\bforward.looking statements?\b",re.I)
_METATEXT_ACTION = re.compile(r"识别|識別|字眼|词语|語句|历史事实|歷史事實|\b(?:identif\w*|words?|historical facts?)\b",re.I)
_RESULT_HEAD = re.compile(r"经营业绩|經營業績|\b(?:operating|interim) results?\b",re.I)
_RESULT_DISCLAIMER = re.compile(r"未必|不代表|并不反映|並不反映|\b(?:not necessarily|not indicative|not representative)\b",re.I)


def source_argument_purpose(value: str) -> str:
    """Local nominal purpose, independent of its grammatical argument slot.

    Unknown is not a product classification. The predicate binder can retain
    a named argument without turning an accounting object or abstract benefit
    into physical operations. Real typed offerings keep their governing head.
    """
    if (accounting_field(value) or _MEMBERSHIP_FINANCIAL_HEAD.search(value)
            or _REPORTING_HEAD.search(value)):
        return 'accounting'
    if abstract_source_argument(value):
        return 'abstract'
    return 'unknown'


@dataclass(frozen=True)
class AssertionRole:
    text: str
    operating: bool
    rule_purpose: str = ""
    # Self-contained source information, NOT verified world/event truth.
    independent_payload: bool | None = None
    # Normalized local witnesses, NOT original offsets or canonical EvidenceSpan.
    payload_witnesses: tuple[str, ...] = ()
    material_payload: bool = False
    # Syntax family is separate from payload strength. The 0.8 compatibility
    # adapter keeps its event/function scope without erasing independently
    # proved quantity/billing disclosures or changing the 0.9 reading policy.
    function_or_event: bool = True
    source_scope: bool = False


@dataclass(frozen=True)
class SourceAssertionRoles:
    clauses: tuple[AssertionRole, ...]
    numeric_ambiguous: bool = False
    numeric_role: str = "unknown"
    bound_operating: bool = False
    raw_structure_complete: bool = False
    numeric_cells_observed: bool = False
    bound_payload: bool = False

    @property
    def operating(self) -> bool:
        return self.bound_operating or any(clause.operating and not clause.rule_purpose for clause in self.clauses)

    @property
    def source_scope(self) -> bool:
        return any(clause.source_scope for clause in self.clauses)

    @property
    def independent_payload(self) -> bool | None:
        if self.bound_payload:
            return True
        values = [clause.independent_payload for clause in self.clauses if not clause.rule_purpose]
        if any(value is True for value in values):
            return True
        if self.clauses and all(value is False for value in values):
            return False
        return None

    @property
    def descriptive_only(self) -> bool:
        return (not self.bound_payload and self.independent_payload is True
                and not any(clause.material_payload for clause in self.clauses if not clause.rule_purpose))


def prepare_source_assertions(text: str, *, work_budget: WorkBudget | None = None) -> SourceAssertionRoles:
    """Prepare one scope's local role evidence; no stage or attribution guess."""
    if work_budget is not None:
        work_budget.charge(SOURCE_DESCRIPTION_SCAN_PASSES * len(text))
    value=matching_reading_text(text)
    clauses=[]
    scope_cache: dict[str, _ScopeArgumentObservation] = {}
    for text_clause in _source_clauses(value,descriptions=False):
        parts = [(part, tuple(_clause_description_proofs(part, work_budget=work_budget, scope_cache=scope_cache)))
                 for part in _source_clauses(text_clause)]
        operating = any(proofs for _, proofs in parts)
        payloads = [True if any(proof.independent is True for proof in proofs) else False if
                    ((proofs and all(proof.independent is False for proof in proofs))
                     or _OBJECTIVE_PREDICATE.search(part)) and abstract_source_argument(part) else None
                    for part, proofs in parts]
        independent = (True if any(value is True for value in payloads) else
                       False if payloads and all(value is False for value in payloads) else None)
        meta_head=_METATEXT_HEAD.search(text_clause)
        meta_action=_METATEXT_ACTION.search(text_clause) if meta_head else None
        product_head=_DESCRIPTION_OBJECT.search(text_clause) if meta_action else None
        # Defining/identifying the language of a statement governs its quoted
        # examples. In a product function the actual product head precedes that
        # predicate instead: software identifying such statements is an offering.
        meta_rule=bool(meta_action and (not product_head or meta_action.start()<product_head.start()))
        purpose=""
        reporting_purpose=source_reporting_purpose(text_clause) if not operating else ''
        if reporting_purpose:
            purpose=reporting_purpose
        elif not operating and _AUDIT_HEAD.search(text_clause) and _AUDIT_ACTION.search(text_clause):
            purpose="audit_procedure"
        elif not operating and (_REPORTING_HEAD.search(text_clause) and _REPORTING_ACTION.search(text_clause)
              or _AWARD_HEAD.search(text_clause) and _AWARD_RULE.search(text_clause)):
            purpose="accounting_policy"
        elif meta_rule or (not operating and _RESULT_HEAD.search(text_clause) and _RESULT_DISCLAIMER.search(text_clause)):
            purpose="reporting_definition"
        witnesses = tuple(dict.fromkeys(proof.witness for _, proofs in parts
                                        for proof in proofs if proof.independent is True))
        material = any(proof.independent is True and (not proof.descriptive_only or proof.material_scope)
                       for _, proofs in parts for proof in proofs)
        function_or_event = any(not proof.descriptive_only for _, proofs in parts for proof in proofs)
        source_scope = any(proof.source_scope for _, proofs in parts for proof in proofs)
        clauses.append(AssertionRole(text_clause,operating,purpose,independent,witnesses,material,
                                     function_or_event, source_scope))
    shape=observe_value_cells(text)
    numeric=shape.unbound_numeric_cells
    return SourceAssertionRoles(tuple(clauses),numeric,
        unbound_numeric_row_role(text) if shape.has_numeric_cell else "unknown",
        raw_structure_complete=shape.complete_value_row,
        numeric_cells_observed=shape.has_numeric_cell)


__all__ = [
    "AssertionRole",
    "SOURCE_DESCRIPTION_SCAN_PASSES",
    "SourceAssertionRoles",
    "STATE_HEAD_PATTERN",
    "abstract_source_argument",
    "descriptive_operating_relation",
    "explicit_description_subject",
    "generic_source_predicate",
    "prepare_source_assertions",
    "source_argument_payload",
    "source_argument_purpose",
    "source_nominal_members",
    "source_reporting_purpose",
]
