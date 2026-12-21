"""739 report lessons: explicit identities, per-product policy, bounded scans."""
from collections import defaultdict

from shapely.geometry import Point
from shapely.ops import nearest_points

from src.domain.pcba_reference import _shape, _number, TOLERANCE

CHECKS={
    "test_pad_size":("逐焊盘测试点尺寸审核","全部明确测试点的铜/开窗及探针接触尺寸，不能从圆盘猜测试用途"),
    "reference_designator":("器件缺少同面丝印位号","当前贴装器件与完整同面丝印文字清单；不能由Gerber描画自动恢复文字"),
    "white_oil_clearance":("白油块与器件/走线冲突","明确白油工艺区域、本体/真实走线及同面安全距离"),
    "pad_dimensions":("引脚焊盘尺寸与批准尺寸核对","对应位号/Pin真实铜盘、数据手册宽长方向及当前允许尺寸"),
    "paste_on_via":("焊膏开窗覆盖Via","明确Via孔跨度、实际锡膏及当前禁印/填孔工艺策略"),
    "test_access":("测试点被器件遮挡","同面明确测试铜盘与真实本体，非PLACE_BOUND或中心点猜测"),
}


def scan_739(raw,available,holes,pads,pad_map,ready,spend,local_copper,layers,emit,coverage,actual=None):
    counts=defaultdict(int);missing=defaultdict(int)
    count=max((r['index'] for r in layers),default=0)
    def rows(key):
        result=raw.get(key,[])
        if not isinstance(result,list) or any(not isinstance(r,dict) for r in result):raise ValueError(key+'必须为对象数组')
        return result
    def limit(value,label):
        result=_number(value,label)
        if result<0:raise ValueError(label+'不能为负')
        return result
    def copper(side):return available.get('copper_'+str(side).lower()) if side in ('TOP','BOTTOM') else None
    def ev(shape,role,ref='',pin=''):return dict(role=role,geometry_wkb=shape.wkb_hex,refdes=ref,pin=str(pin))
    def add(key,row,shape,actual,required,note,status='warn_limit',unit='mm',**attrs):
        film=copper(row.get('side'))
        if not film:missing[key]+=1;return
        emit(film,shape.representative_point(),CHECKS[key][0],'assembly_'+key,actual,required,status,note,unit=unit,
            refdes=str(row.get('refdes') or row.get('id') or ''),pin=str(row.get('pin') or ''),
            requirement_source=row.get('source') or raw.get('source',''),**attrs)
    native=actual or {};test_rows=list(rows('test_pads'))
    for row in test_rows:
        if '_native_identity' in row:raise ValueError('原生身份标记只能由当前解析器提供，不能在工艺要求中自填')
    explicit_test_ids={(str(r.get('refdes','')).upper(),str(r.get('pin','')),r.get('side')) for r in test_rows}
    if native.get('alignment_confirmed') is True:
        for row in native.get('test_pads',[]):
            if (str(row.get('refdes','')).upper(),str(row.get('pin','')),row.get('side')) not in explicit_test_ids:
                test_rows.append(dict(row,_native_identity=True))
    tests=[];measurements=[]
    for row in test_rows:
        spend();film=copper(row.get('side'))
        if not (ready(row) or row.get('_native_identity') is True) or not film:
            missing['test_pad_size']+=1
            measurements.append(dict(refdes=row.get('refdes') or row.get('id'),pin=row.get('pin',''),side=row.get('side'),measured=None,
                required=row.get('min_contact_mm'),unit='mm',status='missing',note='对象身份/对齐/当前铜层未确认，保留此测试点未审核记录'))
            continue
        shape=_shape(row.get('outline'))
        if not local_copper(film,shape).buffer(.002).covers(shape):
            missing['test_pad_size']+=1
            measurements.append(dict(refdes=row.get('refdes') or row.get('id'),pin=row.get('pin',''),side=row.get('side'),measured=None,
                required=row.get('min_contact_mm'),unit='mm',status='missing',note='测试点轮廓与最终铜不一致，未量测'))
            continue
        tests.append((row,shape))
        required=row.get('min_contact_mm')
        mask=available.get('mask_'+row['side'].lower())
        actual=None;state='missing';note='缺探针尺寸要求或已确认开窗，不把铜盘外接矩形当接触直径'
        exposed=None
        if mask:
            exposed=shape.intersection(mask['geometry'])
            if not exposed.is_empty:
                point=exposed.centroid
                # Conservative circular contact diameter inside the exposed pad,
                # including cutouts. No max-bbox width or invented probe offset.
                actual=2*point.distance(exposed.boundary) if exposed.covers(point) else 0
        if required is not None and actual is not None:
            required=limit(required,'测试点接触直径');counts['test_pad_size']+=1
            state='fail' if actual<required-TOLERANCE else 'warn_limit' if actual<required+TOLERANCE else 'pass'
            note='明确测试点铜与实际阻焊交集的质心内接圆保守接触直径；非中心距/包围盒'
            if state!='pass':add('test_pad_size',row,shape,actual,required,note,state,
                measurement_basis='exposed_centroid_inscribed_diameter',evidence_geometry=[ev(shape,'test_pad',row.get('refdes',''),row.get('pin',''))])
        else:missing['test_pad_size']+=1
        measurements.append(dict(item=CHECKS['test_pad_size'][0],field='assembly_test_pad_size',refdes=row.get('refdes') or row.get('id'),
            pin=row.get('pin',''),side=row['side'],measured=actual,required=required,unit='mm',status=state,note=note))
    if raw.get('complete',{}).get('test_pads') is not True:missing['test_pad_size']+=1
    # A complete text identity inventory is required before claiming a label absent.
    text=raw.get('silkscreen_inventory',{})
    if not isinstance(text,dict):raise ValueError('silkscreen_inventory必须为对象')
    complete=text.get('complete',{})
    if not isinstance(complete,dict):raise ValueError('丝印complete需要按TOP/BOTTOM声明')
    if any(type(v) is not bool for v in complete.values()):raise ValueError('丝印完整性标识必须为布尔值')
    texts=text.get('records',[])
    if not isinstance(texts,list) or any(not isinstance(t,dict) for t in texts):raise ValueError('丝印records必须为数组')
    components=list(rows('components'))
    if any('_native_identity' in row for row in components) or '_native_identity' in text:
        raise ValueError('原生身份标记不能由工艺JSON覆盖')
    if not components and native.get('alignment_confirmed') is True:
        components=[dict(r,_native_identity=True) for r in native.get('components',[])]
    if not text and native.get('alignment_confirmed') is True and native.get('silkscreen_complete') is True:
        text=dict(confirmed=True,source=native.get('source'),_native_identity=True,
            complete=dict(TOP=True,BOTTOM=True),records=native.get('silkscreen_records',[]))
        complete=text['complete'];texts=text['records']
    for row in components:
        spend()
        for key in ('dnp','silkscreen_required'):
            if key in row and type(row[key]) is not bool:raise ValueError(key+'必须为布尔值')
        if row.get('dnp') is True or row.get('silkscreen_required') is False:continue
        side=row.get('side')
        if not (ready(row) or row.get('_native_identity') is True) or side not in ('TOP','BOTTOM') or not row.get('refdes'):
            missing['reference_designator']+=1;continue
        if not (ready(text) or text.get('_native_identity') is True) or complete.get(side) is not True:
            missing['reference_designator']+=1;continue
        if any(t.get('side')==side and t.get('confirmed') is not True for t in texts):
            missing['reference_designator']+=1;continue
        found=any(t.get('side')==side and t.get('confirmed') is True and str(t.get('text','')).strip().upper()==str(row['refdes']).upper() for t in texts)
        counts['reference_designator']+=1
        if not found:
            if row.get('outline'):shape=_shape(row['outline'])
            elif row.get('x_mm') is not None and row.get('y_mm') is not None:shape=Point(_number(row['x_mm'],'器件X'),_number(row['y_mm'],'器件Y'))
            else:missing['reference_designator']+=1;continue
            add('reference_designator',row,shape,0,1,'完整同面丝印文字清单未找到该贴装器件位号；缺省只作评审，不把图形无文字当漏件',
                'fail' if row.get('silkscreen_required') is True else 'warn_limit',unit='count',
                evidence_geometry=[ev(shape,'component_body',row['refdes'])])
    bodies=[]
    for row in rows('bodies'):
        if ready(row) and row.get('side') in ('TOP','BOTTOM') and row.get('outline'):
            bodies.append((row,_shape(row['outline'])))
    for row in rows('white_oil_regions'):
        spend()
        if not ready(row) or row.get('side') not in ('TOP','BOTTOM') or row.get('process')!='white_oil':
            missing['white_oil_clearance']+=1;continue
        shape=_shape(row.get('outline'));policy=row.get('min_clearance_mm')
        required=limit(policy,'白油安全距离') if policy is not None else None
        if raw.get('complete',{}).get('traces') is not True:missing['white_oil_clearance']+=1
        for body,body_shape in bodies:
            spend()
            if body['side']!=row['side']:continue
            actual=shape.distance(body_shape);overlap=shape.intersection(body_shape)
            counts['white_oil_clearance']+=1
            if overlap.area>.002**2 or required is not None and actual<required+TOLERANCE:
                p,q=nearest_points(shape,body_shape)
                add('white_oil_clearance',row,overlap if not overlap.is_empty else shape,actual,required,
                    '明确同面白油块与真实器件本体重合/净距不足；不混用另一面器件',
                    'fail' if required is not None and actual<required-TOLERANCE else 'warn_limit',other_refdes=body.get('refdes'),
                    witness_mm=[list(p.coords)[0],list(q.coords)[0]],evidence_geometry=[ev(shape,'white_oil'),ev(body_shape,'component_body',body.get('refdes',''))])
        for trace in rows('traces'):
            spend()
            if trace.get('side')!=row['side']:continue
            if not ready(trace):missing['white_oil_clearance']+=1;continue
            trace_shape=_shape(trace.get('outline'));film=copper(row['side'])
            if not film or not local_copper(film,trace_shape).buffer(.002).covers(trace_shape):missing['white_oil_clearance']+=1;continue
            actual=shape.distance(trace_shape);counts['white_oil_clearance']+=1
            if shape.intersects(trace_shape) or required is not None and actual<required+TOLERANCE:
                add('white_oil_clearance',row,shape,actual,required,'明确白油区底部存在同面实际走线/安全距离不足；任意铜皮不自动当走线',
                    'fail' if required is not None and actual<required-TOLERANCE else 'warn_limit',other_object_id=trace.get('id'),
                    evidence_geometry=[ev(shape,'white_oil'),ev(trace_shape,'trace')])
    for row in rows('pads'):
        if not any(row.get(k) is not None for k in ('width_min_mm','width_max_mm','length_min_mm','length_max_mm')):continue
        spend();key=(str(row.get('refdes','')).upper(),str(row.get('pin','')),row.get('side'));matches=pad_map.get(key,[])
        if not ready(row) or len(matches)!=1:missing['pad_dimensions']+=1;continue
        _,shape=matches[0];film=copper(row.get('side'))
        if not film or not local_copper(film,shape).buffer(.002).covers(shape):missing['pad_dimensions']+=1;continue
        from src.domain.pcba_reference import _axis
        axis=_axis(row.get('width_direction'))
        for name,vector in (('width',axis),('length',(-axis[1],axis[0]))):
            values=[x*vector[0]+y*vector[1] for x,y in shape.exterior.coords];actual=max(values)-min(values)
            for direction in ('min','max'):
                value=row.get(name+'_'+direction+'_mm')
                if value is None:continue
                required=limit(value,'焊盘'+name+'尺寸');counts['pad_dimensions']+=1
                lower=row.get(name+'_min_mm');upper=row.get(name+'_max_mm')
                if lower is not None and upper is not None and limit(lower,'下限')>limit(upper,'上限'):raise ValueError('焊盘尺寸下限不能高于上限')
                bad=actual<required-TOLERANCE if direction=='min' else actual>required+TOLERANCE
                if bad:add('pad_dimensions',row,shape,actual,required,'明确数据手册轴向的铜盘投影尺寸'+('不足' if direction=='min' else '过大')+'；非MPN猜尺寸','fail',
                    comparison=direction,measurement_basis=name+'_projection',evidence_geometry=[ev(shape,'smd_pad',row.get('refdes',''),row.get('pin',''))])
    paste_policy=raw.get('paste_via_policy',{})
    if not isinstance(paste_policy,dict):raise ValueError('paste_via_policy必须为对象')
    if 'forbidden' in paste_policy and type(paste_policy['forbidden']) is not bool:raise ValueError('禁印锡策略必须为布尔值')
    if ready(paste_policy) and paste_policy.get('forbidden') is True:
        for _,hole in holes:
            spend()
            if str(hole.get('kind','')).lower()!='via':continue
            for side in ('TOP','BOTTOM'):
                a,b=hole.get('start_layer'),hole.get('end_layer');idx=1 if side=='TOP' else count
                if a is not None and b is not None and not a<=idx<=b:continue
                paste=available.get('paste_'+side.lower())
                if not paste:missing['paste_on_via']+=1;continue
                counts['paste_on_via']+=1;overlap=paste['geometry'].intersection(hole['geometry'])
                if overlap.area>.002**2:add('paste_on_via',dict(paste_policy,side=side,id=hole.get('id')),overlap,overlap.area,0,
                    '当前批准策略禁止在Via上印锡；同跨度实际孔与锡膏开窗相交',
                    'fail' if a is not None and b is not None and hole.get('alignment_confirmed') is True else 'warn_limit',unit='mm2',
                    other_object_id=hole.get('id'),evidence_geometry=[ev(hole['geometry'],'hole'),ev(overlap,'paste')])
    for test,test_shape in tests:
        for body,shape in bodies:
            spend()
            if body['side']!=test['side']:continue
            counts['test_access']+=1;overlap=shape.intersection(test_shape)
            if overlap.area>.002**2:add('test_access',test,overlap,overlap.area,0,'同面真实本体覆盖测试点铜盘，需结合实际测试方向/治具确认',unit='mm2',
                other_refdes=body.get('refdes'),evidence_geometry=[ev(test_shape,'test_pad',test.get('refdes',''),test.get('pin','')),ev(shape,'component_body',body.get('refdes',''))])
    for key,(label,need) in CHECKS.items():
        coverage.append(dict(rule='assembly_'+key,label=label,status='partial' if counts[key] else 'missing',checked=counts[key],missing=missing[key],
            note=f'{label}：已审核{counts[key]}项，缺资料{missing[key]}项；仅确认对象范围',required_data=need,
            measurements=measurements if key=='test_pad_size' else []))
