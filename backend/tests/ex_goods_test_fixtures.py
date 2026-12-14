"""Shared synthetic EX goods trees; no dependency on origin validation.

Copied test data only. Importing a description test must not require another
business validator or imply that its rule is enabled in this candidate.
"""
from test_ex_conditional_validation import document
from test_ex_goods_validation import put_at

def goods(tree,index=2):
 shipment=next(n for n in tree['children'] if n['tag']=='GoodsShipment')
 return [n for n in shipment['children'] if n['tag']=='GoodsItem'][index-1]

def fixture(dt='EX',procedure='21',country='LT'):
 tree=document(dt=dt,procedures=('10',procedure))
 for i in (1,2):
  g=goods(tree,i)
  g['children']=[n for n in g['children'] if n['tag'] not in ('countryOfOrigin','regionOfDispatch','AdditionalProcedure')]
  for tag,value in [('sequenceNumber','1'),('typeOfPackages','BX'),('numberOfPackages','1'),('shippingMarks',f'KEEP-{i}')]:
   put_at(tree,f'GoodsShipment/GoodsItem[{i}]/Packaging/{tag}',value)
 if country is not None:put_at(tree,'GoodsShipment/GoodsItem[2]/countryOfOrigin',country)
 return tree
