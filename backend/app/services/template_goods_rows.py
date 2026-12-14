"""Bounded goods-row operations against paths in the base declaration version."""
from copy import deepcopy

def apply_goods_rows(tree, operations):
    if not operations:return []
    targets=[];deleted=set();affected={};audit=[]
    for op in operations:
        path=tuple(op.path);parent=tree
        for i in path[:-1]:
            if i<0 or i>=len(parent.get('children',[])):raise ValueError('Prekės eilutė nerasta.')
            parent=parent['children'][i]
        index=path[-1]
        if index<0 or index>=len(parent.get('children',[])):raise ValueError('Prekės eilutė nerasta.')
        node=parent['children'][index]
        if parent['tag']!='GoodsShipment' or node['tag']!='GoodsItem':raise ValueError('Veiksmas leidžiamas tik prekių siuntos prekės eilutei.')
        if op.action=='remove':
            if path in deleted:raise ValueError('Eilutė jau pažymėta pašalinimui.')
            deleted.add(path)
        targets.append((op,path,parent,node));affected[id(parent)]=parent
    if any(path in deleted and op.action=='copy' for op,path,_,_ in targets):
        raise ValueError('Tos pačios eilutės kopijuoti ir pašalinti vienu metu negalima.')
    # Resolve all paths before mutating any sibling indices.
    for op,path,parent,node in targets:
        if op.action=='copy':
            copy=deepcopy(node)
            last=max(i for i,n in enumerate(parent['children']) if n['tag']=='GoodsItem')
            parent['children'].insert(last+1,copy)
        else:
            parent['children']=[child for child in parent['children'] if child is not node]
        audit.append({'action':op.action,'source_path':list(path),'row':deepcopy(node)})
    for parent in affected.values():
        goods=[n for n in parent['children'] if n['tag']=='GoodsItem']
        if not goods:raise ValueError('Siuntoje turi likti bent viena prekės eilutė.')
        if len(goods)>999:raise ValueError('Siuntoje leidžiama iki 999 prekių eilučių.')
    # Renumber only row-level identifiers, never nested document/package sequence numbers.
    declaration_number=0
    def renumber(node):
        nonlocal declaration_number
        if node['tag']=='GoodsShipment':
            local=0
            for item in node['children']:
                if item['tag']!='GoodsItem':continue
                local+=1;declaration_number+=1
                for field in item['children']:
                    if field['tag']=='goodsItemNumber':field['text']=str(local)
                    elif field['tag']=='declarationGoodsItemNumber':field['text']=str(declaration_number)
        for child in node.get('children',[]):renumber(child)
    renumber(tree)
    return audit
