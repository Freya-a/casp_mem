"""Export metrics from experiment runs to CSV and a Markdown paper table."""
import argparse
import csv
import json
from pathlib import Path


def generate_reports(paths,csv_path,markdown_path):
    rows=[]
    for path in paths:
        path=Path(path);data=json.loads(path.read_text(encoding='utf-8'))
        for group,block in data['groups'].items():
            for metric,result in block['metrics'].items():
                rows.append({'run_id':data.get('run_id',path.parent.name),'group':group,'metric':metric,
                             'value':result['value'],'n':result['n'],'n_unavailable':result.get('n_unavailable',0),
                             'value_all':result.get('value_all'),'n_all':result.get('n_all'),
                             'n_population':result.get('n_population'),'n_empty_retrieval':result.get('n_empty_retrieval'),
                             'n_unknown_retrieval':result.get('n_unknown_retrieval'),
                             'sample_count':block['sample_count'],'pending_manual_review':block.get('pending_manual_review'),
                             'unavailable_reasons':json.dumps(result.get('unavailable_reasons',{}),ensure_ascii=False,sort_keys=True)})
            for name,count in block.get('audit_counts',{}).items():
                rows.append({'run_id':data.get('run_id',path.parent.name),'group':group,'metric':name,
                             'value':count['count'],'n':count['denominator'],'n_unavailable':0,
                             'value_all':None,'n_all':None,
                             'n_population':None,'n_empty_retrieval':None,'n_unknown_retrieval':None,
                             'sample_count':block['sample_count'],'pending_manual_review':block.get('pending_manual_review'),
                             'unavailable_reasons':'{}'})
    csv_path=Path(csv_path);markdown_path=Path(markdown_path)
    csv_path.parent.mkdir(parents=True,exist_ok=True);markdown_path.parent.mkdir(parents=True,exist_ok=True)
    with csv_path.open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=('run_id','group','metric','value','n','value_all','n_all','n_population','n_empty_retrieval','n_unknown_retrieval','n_unavailable','sample_count','pending_manual_review','unavailable_reasons'));writer.writeheader();writer.writerows(rows)
    lines=['| Run | Group | Metric | Value (valid n) | Value (all n) | Unavailable |', '| --- | --- | --- | ---: | ---: | ---: |']
    for r in rows:
        val='N/A' if r['value'] is None else f"{r['value']:.4f}"
        esc=lambda v:str(v).replace('|','\\|').replace('\n',' ')
        allval='—' if r['n_all'] is None else ('N/A' if r['value_all'] is None else f"{r['value_all']:.4f}")+f" (n={r['n_all']})"
        lines.append(f"| {esc(r['run_id'])} | {esc(r['group'])} | {esc(r['metric'])} | {val} (n={r['n']}) | {allval} | {r['n_unavailable']} |")
    lines.append('\n注：n 为各指标有效分母；跨度保留率的 n 为跨度数，其余通常为样本数。操作与裁判状态行的 Value 是数量，n 是该组样本总数。fallback_add 同时计入 casp_gate_rejected，不计入 update_reported。HaluMem 更新指标的 all 分母仅包含检索非空的更新点；样本总数、空检索和未知检索数见 CSV。具体不可用原因及待人工复核数见 CSV 和各 metrics.json。')
    markdown_path.write_text('\n'.join(lines)+'\n',encoding='utf-8')


def main():
    root=Path(__file__).resolve().parents[1];parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs',nargs='+',help='run ID or metrics.json path')
    parser.add_argument('--csv',default=str(root/'results/eval_summary.csv'))
    parser.add_argument('--markdown',default=str(root/'results/eval_summary.md'))
    args=parser.parse_args();paths=[]
    for run in args.runs:
        p=Path(run);p=p if p.is_file() else root/'results'/run/'metrics.json'
        if not p.is_file():parser.error(f'metrics file not found: {p}')
        paths.append(p)
    generate_reports(paths,args.csv,args.markdown)
    print(f'Wrote {args.csv} and {args.markdown}')

if __name__=='__main__':main()
