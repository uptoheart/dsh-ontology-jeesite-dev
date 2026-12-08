"""M1 表名映射：alias → tableName（不含 domain_prefix）。

历史遗留：仅供存量 M1 缺少 tableName 时兜底。新域必须在 M1 中显式声明 tableName，
唯一语义来源是 docs/ontology/m1-*-object-model.yaml。
"""

TABLE_NAME_MAP = {
    # ctrl 域（fin_bud_ctrl_）
    "ControlObject": "object",
    "ControlObjectDataObject": "object_data_object",
    "ControlObjectModel": "object_model",
    "ModelSourceView": "model_source_view",
    "ModelEffectCondition": "model_effect_cond",
    "ConvertTemplate": "convert_template",
    "FieldConvertDefine": "field_convert_def",
    "DataObject": "data_object",
    "DataObjectField": "data_object_field",
    "OperationType": "operation_type",
    "OperationTypeApplyScope": "operation_type_apply_scope",
    "ExecutionRequest": "exec_request",
    "BudgetLedgerEntry": "budget_ledger",
    "BillState": "bill_state",
    "SourceViewJoin": "source_view_join",
    "JoinCondition": "view_join_cond",
    # basecfg 域（fin_bud_basecfg_）
    "BudOrg": "budorg",
    "OrgMap": "orgmap",
    "OrgMapValue": "orgmap_value",
    "BudAcct": "budacct",
    "AcctMap": "acctmap",
    "AcctMapValue": "acctmap_value",
    "OrgAcct": "orgacct",
    "BudDim": "buddim",
    "DimVal": "dimval",
    "DimMap": "dmmap",
    "DimMapDim": "dmmap_dim",
    "DimValMap": "dimvalmap",
    "DimValMapOrg": "dimvalmap_org",
    # rulecfg 域（fin_bud_rulecfg_）
    "BudCat": "budcat",
    "BudModel": "budmodel",
    "BudModelDim": "budmodel_dim",
    "CtrlStrategy": "ctrlstrategy",
    "CtrlRule": "ctrlrule",
    # compile 域（fin_bud_compile_）
    "Compile": "compile",
    "ImportLog": "import_log",
    # adjust 域（fin_bud_adjust_）
    "Adjust": "adjust",
}


def full_table_name(domain_prefix, alias):
    tn = TABLE_NAME_MAP.get(alias)
    if tn is None:
        raise KeyError("未在 TABLE_NAME_MAP 中找到 alias=%s 的表名映射" % alias)
    return "%s_%s" % (domain_prefix, tn)
