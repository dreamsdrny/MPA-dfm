"""SMT on current source evidence, without cross-origin geometry fabrication."""
from copy import deepcopy
from uuid import uuid4

from src.infrastructure.snapshots import verify_sources


def analyze_current_smt(payload, imported, settings, snapshot, progress=None):
    from src.application.overall_analysis import compute_smt_snapshot
    from src.application.smt_workflow import design_facts
    from src.domain.smt_rules import analyze_smt,summarize_smt
    from src.application.common import attach_summary
    result=payload['result'];snapshot=deepcopy(snapshot);progress=progress or (lambda _:None)
    verify_sources(imported['sources'])
    verify_sources(settings.get('options',{}).get('configuration_sources',[]))
    native=result.get('native_extraction')
    if imported['kind']=='brd' and native:
        from src.brd_input import content_sha256
        expected=result.get('input_brd_sha256')
        if (not expected or native.get('source_brd_sha256')!=expected or
                imported.get('data',{}).get('_import_sha256',expected)!=expected or content_sha256(imported['source'])!=expected):
            raise ValueError('SMT原生提取来源与当前BRD内容哈希不一致，拒绝跨板对象')
    # A BRD-bound object file remains exclusive to that board. ODB/Gerber never
    # inherits BRD coordinates from merely living in the same input set.
    if imported['kind']=='brd' and native and not settings.get('multi_source'):
        design=deepcopy(result.get('analyzed_design',{}))
        design.update(_input_brd=imported['source'],_native_payload=native,_brd_sha256=result.get('input_brd_sha256'))
        smt=compute_smt_snapshot(snapshot,design,result,progress=progress)
    else:
        if snapshot.get('evidence_path') or snapshot.get('assembly_rules_path'):
            raise ValueError('BRD绑定SMT对象/装配规则入口仅用于BRD；制造文件使用当前来源pcba_requirements工艺/对象配置')
        from src.adapters.smt_configuration import verify_profile_document
        verify_profile_document(snapshot['doc']);verify_profile_document(snapshot.get('baseline'))
        facts=design_facts(result.get('analyzed_design',{}),snapshot['fields'],snapshot.get('overrides'))
        smt=analyze_smt(snapshot['doc'],snapshot['key'],facts)
        smt.update(assembly_findings=[],assembly_coverage=[],assembly_errors=[],input_brd_sha256=None,
            inspection_mode='当前制造来源已解析对象及明确工艺要求；不冒充BRD/VPL/完整实体或全板SMT认证')
        if snapshot.get('baseline'):
            from src.domain.smt_rules import compare_smt_baseline
            baseline=snapshot['baseline'];key=next(iter(baseline['profiles']))
            smt['baseline_comparison']=compare_smt_baseline(snapshot['doc'],snapshot['key'],baseline,key)
            smt.setdefault('profile_sources',[]).extend([dict(path=baseline['path'],sha256=baseline['sha256'])] if baseline.get('sha256') else [])
    # Preserve exactly the source-bound PCB assembly evidence for SMT too. This
    # supplements native SMT rules, not electrical width/spacing or capability
    # placeholders, and never turns their partial coverage into production PASS.
    supported=lambda field:str(field).startswith(('assembly_','pcba_')) or field in (
        'design_smd_pad_hole','object_pad_mask_covered','object_pad_spacing','object_paste_bridge','design_component_body_spacing')
    findings=[]
    for row in result.get('problem_locations',[]):
        if not supported(row.get('field')) or row.get('status') not in ('fail','warn_limit','review'):continue
        findings.append(dict(row,id=row.get('finding_id') or row.get('field'),label=row.get('item') or row.get('field'),
            actual=row.get('measured'),requirement=row.get('capability',row.get('required')),
            reason=row.get('note',''),status='fail' if row['status']=='fail' else 'review',
            severity='high' if row['status']=='fail' else 'medium',
            side='BOTTOM' if 'bottom' in str(row.get('layer','')).lower() else 'TOP' if 'top' in str(row.get('layer','')).lower() else row.get('side',''),
            picture_owner='pcb_source',advice='按当前器件/工艺要求核对实际对象、限值和来源，复测全部记录'))
    smt.setdefault('assembly_findings',[]).extend(findings)
    for row in result.get('geometry_coverage',[]):
        if supported(row.get('rule')):
            smt.setdefault('assembly_coverage',[]).append(dict(check_key=row['rule'],label=row.get('label') or row['rule'],
                phase='partial' if row.get('checked') else 'unavailable',verdict='review',checked=row.get('checked',0),
                missing=row.get('missing',1),required_data=row.get('required_data') or row.get('note'),full_board_complete=False))
    smt['assembly_errors']=list(dict.fromkeys(smt.get('assembly_errors',[])+[
        '当前来源SMT按已确认对象执行；资料完整性、实测、治具/设备及未取得语义仍需复核，不能全板放行']))
    smt['picture_pcb_sources']={k:deepcopy(result.get(k,{})) for k in ('geometry_sources','report_geometry_sources')}
    smt['test_pad_measurements']=[deepcopy(m) for row in result.get('geometry_coverage',[]) if row.get('rule')=='assembly_test_pad_size' for m in row.get('measurements',[])]
    smt['linked_source_fingerprints']=list(smt.get('linked_source_fingerprints',[]))+deepcopy(result.get('input_fingerprints',[]))
    smt['input_source']=imported['source'];smt['source_kind']=imported['kind'];smt['customer_certification']=False
    if imported['kind']!='brd':smt['input_brd']=''
    summarize_smt(smt)
    from src.adapters.smt_configuration import verify_profile_document
    verify_profile_document(snapshot['doc']);verify_profile_document(snapshot.get('baseline'))
    run_id=str(uuid4());result['overall_run_id']=smt['overall_run_id']=run_id
    attach_summary('smt',smt,smt.get('linked_source_fingerprints',[]))
    verify_sources(imported['sources']);verify_sources(smt.get('linked_source_fingerprints',[]))
    payload['smt']=smt
    return payload
