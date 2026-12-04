"""Build the local public-food snapshot from an official USDA JSON archive.

No API key or database connection. Pass the downloaded archive and source URL.
Numbers are copied only when nutrient ID and unit agree; unknown stays null.
"""
from pathlib import Path
import argparse,hashlib,json,math,zipfile

ROOT=Path(__file__).resolve().parents[2]
FIELDS={'energy_kcal':([1008,2047,2048],'kcal'),'protein_g':([1003],'g'),
 'fat_g':([1004],'g'),'carbohydrate_g':([1005],'g'),'fiber_g':([1079],'g'),
 'sodium_mg':([1093],'mg'),'calcium_mg':([1087],'mg'),'iron_mg':([1089],'mg')}

def normalize(raw,selection,provenance):
    ns={n['nutrient']['id']:n for n in raw.get('foodNutrients',[])};values={};refs={}
    for key,(ids,unit) in FIELDS.items():
        n=next((ns[i] for i in ids if i in ns and ns[i].get('amount') is not None),None)
        if n is None:values[key]=None;continue
        if n['nutrient']['unitName'].lower()!=unit:raise ValueError('Unexpected USDA unit for '+key)
        value=n['amount']
        if not isinstance(value,(int,float)) or isinstance(value,bool) or not math.isfinite(value) or value<0:raise ValueError('Invalid USDA nutrient amount')
        values[key]=value
        refs[key]=dict(nutrient_id=n['nutrient']['id'],unit=unit,derivation=n.get('foodNutrientDerivation',{}))
    fid=raw['fdcId']
    return dict(id='FDC:'+str(fid),name=selection['name'],description=raw['description'],
        food_group=selection['food_group'],fdc_id=fid,data_type=raw['dataType'],
        publication_date=raw.get('publicationDate'),retrieved_at=provenance['retrieved_at'],
        source='USDA FoodData Central',license='CC0-1.0',
        source_url=f'https://fdc.nal.usda.gov/food-details/{fid}/nutrients',
        reference_amount=100,reference_unit='g',nutrients_per_100g=values,nutrient_provenance=refs,
        allergen_candidates=selection['allergen_candidates'],
        allergen_scope='类别提示，不能代替完整配料与交叉接触标签核对。',
        raw_sha256=hashlib.sha256(json.dumps(raw,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest(),
        archive_sha256=provenance['archive_sha256'],dataset_release=provenance['dataset_release'],
        scope='美国通用食品参照；以原文生熟/加工状态及可食部分100克为准，不等同中国品牌或餐馆菜品。未知成分不补零。')

def main():
    p=argparse.ArgumentParser();p.add_argument('archive',type=Path);p.add_argument('--source-url',required=True)
    p.add_argument('--retrieved-at',required=True);p.add_argument('--release',required=True);args=p.parse_args()
    if not args.source_url.startswith('https://fdc.nal.usda.gov/'):raise ValueError('Official USDA source required')
    provenance=dict(source_url=args.source_url,retrieved_at=args.retrieved_at,dataset_release=args.release,
        archive_sha256=hashlib.sha256(args.archive.read_bytes()).hexdigest(),license='CC0-1.0',
        license_url='https://fdc.nal.usda.gov/api-guide/#licensing')
    with zipfile.ZipFile(args.archive) as archive:
        name=next(n for n in archive.namelist() if n.endswith('.json'))
        if archive.getinfo(name).file_size>300_000_000:raise ValueError('Archive too large')
        records=json.loads(archive.read(name))['FoundationFoods']
    by_id={r['fdcId']:r for r in records};folder=ROOT/'knowledge/v26'
    selected=json.loads((folder/'food_selection.json').read_text());raw=[by_id[x['fdc_id']] for x in selected]
    foods=[normalize(r,s,provenance) for r,s in zip(raw,selected)]
    for name,value in [('foods.json',foods),('fdc_selected_raw.json',raw),('food_source.json',provenance)]:
        (folder/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    print('Built',len(foods),'source-traceable foods')
if __name__=='__main__':main()
