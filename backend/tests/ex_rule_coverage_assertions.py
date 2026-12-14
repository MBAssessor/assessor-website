"""Exact declared EX rule IDs, not a business-completeness or PASS assertion.

Baseline: 109 IDs in the retained local rule inventory. New bounded validators
add R965, R1185, R581 and R1199. R966/R973 declare pending date-context
obligations only, alongside R1026 and R731/R1236 context obligations;
none of these IDs establishes complete validation.
"""
EXPECTED_EX_CONDITIONAL_RULES = frozenset(['R1028LT', 'R1029LT', 'R1030LT', 'R1034LT', 'R1037LT', 'R1038LT', 'R1039LT', 'R1042LT', 'R1043LT', 'R1126LT', 'R1127LT', 'R1128LT', 'R1130LT', 'R1162LT', 'R1168LT', 'R1185LT', 'R1189LT', 'R1199LT', 'R1212LT', 'R1221LT', 'R1223LT', 'R1224LT', 'R1226LT', 'R1232LT', 'R1233LT', 'R1234LT', 'R580LT', 'R581LT', 'R589LT', 'R596LT', 'R597LT', 'R598LT', 'R599LT', 'R613LT', 'R614LT', 'R637LT', 'R641LT', 'R645LT', 'R654LT', 'R655LT', 'R675LT', 'R686LT', 'R720LT', 'R721LT', 'R723LT', 'R724LT', 'R725LT', 'R726LT', 'R727LT', 'R728LT', 'R730LT', 'R733LT', 'R735LT', 'R736LT', 'R737LT', 'R738LT', 'R739LT', 'R740LT', 'R743LT', 'R744LT', 'R745LT', 'R746LT', 'R747LT', 'R749LT', 'R750LT', 'R751LT', 'R752LT', 'R753LT', 'R754LT', 'R755LT', 'R759LT', 'R760LT', 'R761LT', 'R762LT', 'R763LT', 'R766LT', 'R767LT', 'R768LT', 'R769LT', 'R770LT', 'R771LT', 'R774LT', 'R900LT', 'R902LT', 'R903LT', 'R905LT', 'R906LT', 'R907LT', 'R908LT', 'R909LT', 'R910LT', 'R916LT', 'R917LT', 'R918LT', 'R919LT', 'R920LT', 'R921LT', 'R922LT', 'R923LT', 'R926LT', 'R927LT', 'R928LT', 'R932LT', 'R933LT', 'R936LT', 'R942LT', 'R963LT', 'R965LT', 'R967LT', 'R968LT', 'R969LT', 'R970LT', 'R972LT'])


EXPECTED_EX_CONDITIONAL_RULES = EXPECTED_EX_CONDITIONAL_RULES | {'R966LT', 'R973LT', 'R1026LT', 'R731LT', 'R1236LT', 'R911LT', 'R925LT', 'R931LT', 'R1040LT', 'R1041LT', 'R647LT', 'R729LT', 'R1209LT', 'R773LT', 'R776LT', 'R777LT'}


EXPECTED_EX_CONDITIONAL_RULES = EXPECTED_EX_CONDITIONAL_RULES | {'R757LT', 'R758LT'}


EXPECTED_EX_CONDITIONAL_RULES = EXPECTED_EX_CONDITIONAL_RULES | {'R742LT', 'R912LT'}


EXPECTED_EX_CONDITIONAL_RULES = EXPECTED_EX_CONDITIONAL_RULES | {'R1250LT', 'R939LT'}


EXPECTED_EX_CONDITIONAL_RULES = EXPECTED_EX_CONDITIONAL_RULES | {'R590LT'}

# EX17 reconciliation: declarations include pending context obligations;
# this union is deliberately not an assertion of complete business coverage.
EXPECTED_EX_CONDITIONAL_RULES = EXPECTED_EX_CONDITIONAL_RULES | {
    'R1143LT','R940LT','R1045LT','R1131LT','R1153LT','R974LT',
    'R620LT','R756LT','R606LT','R607LT','R608LT','R610LT','R611LT','R765LT', 'R778LT', 'R779LT'}


def assert_ex_rule_coverage(case, report):
    rules = report['conditional_checks']['rules']
    case.assertEqual(len(rules), len(set(rules)), 'Duplicate conditional rule declaration')
    case.assertEqual(set(rules), EXPECTED_EX_CONDITIONAL_RULES)
    case.assertFalse(report['conditional_checks']['complete'])
    case.assertFalse(report['business_rules_checked'])
    case.assertFalse(report['ready_for_submission'])
