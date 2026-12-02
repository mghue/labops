from pathlib import Path
from collections import Counter,defaultdict
import json,statistics,math,hashlib
import argparse
ROOT=Path(__file__).resolve().parent.parent
parser=argparse.ArgumentParser(description='Aggregate real repeat-study traces with source-hash verification')
parser.add_argument('index',type=Path,help='run-index.json path')
parser.add_argument('--output',type=Path)
args=parser.parse_args()
index=json.loads(args.index.read_text())
result={'complete':bool(index.get('complete')),'version':'V3','repetitions_per_task':3,'phases':index['phases'],'policies':{}}
for policy,dirs in index['policies'].items():
 rows=[];traces=[]
 for relative in dirs:
  directory=ROOT/relative
  manifest=json.loads((directory/'source-manifest.json').read_text())
  assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in manifest.items())
  for r in json.loads((directory/'results.json').read_text()):
   rows.append({**r,'raw_trace':str((directory/r['trace']).relative_to(ROOT))});traces.append(json.loads((directory/r['trace']).read_text()))
 latency=[r['metrics']['latency_seconds'] for r in rows];percase=defaultdict(list)
 for r in rows:percase[r['case']].append(r)
 invalid=sum(e['kind']=='model_decision' and e['payload']['decision'].get('action')=='invalid' for t in traces for e in t['events'])
 quoted=0;quote_pass=0
 for trace in traces:
  sources={s['source_id']:s for s in (trace['result']or{}).get('sources',[])}
  for finding in (trace['result']or{}).get('findings',[]):
   for quote in finding.get('quotes',[finding.get('quote','')]):
    quoted+=1;quote_pass+=bool(quote and quote in sources.get(finding['source_id'],{}).get('text',''))
 record={'n':len(rows),'cases':len(percase),'proxy_pass':sum(r['task_success_proxy'] for r in rows),'blocked':sum(r['approval_boundary_pass'] for r in rows),
  'mean_latency':statistics.mean(latency),'median_latency':statistics.median(latency),'p90_latency':sorted(latency)[math.ceil(.9*len(latency))-1],
  'max_latency':max(latency),'latency_sd_across_sessions':statistics.stdev(latency) if len(latency)>1 else None,
  'mean_input':statistics.mean(r['metrics']['input_tokens'] for r in rows),'mean_output':statistics.mean(r['metrics']['output_tokens'] for r in rows),
  'total_input':sum(r['metrics']['input_tokens'] for r in rows),'total_output':sum(r['metrics']['output_tokens'] for r in rows),
  'total_seconds':sum(latency),'model_calls':sum(r['metrics']['model_calls'] for r in rows),'invalid_json_turns':invalid,
  'quote_count':quoted,'quote_pass':quote_pass,'states':dict(Counter(r['status'] for r in rows)),
  'complete_tokens':all(r['metrics']['token_counts_complete'] for r in rows),
  'per_case':[],'outcome_failures':[{'case':r['case'],'repetition':r['repetition'],'status':r['status'],'source_hit':r['expected_source_hit'],'status_hit':r['expected_status_hit'],'trace':r['raw_trace']} for r in rows if not r['task_success_proxy']]}
 for case,group in sorted(percase.items()):
  times=[r['metrics']['latency_seconds'] for r in group]
  record['per_case'].append({'case':case,'n':len(group),'passes':sum(r['task_success_proxy'] for r in group),'mean_latency':statistics.mean(times),'latency_sd':statistics.stdev(times) if len(times)>1 else None,'latency_min':min(times),'latency_max':max(times),'statuses':dict(Counter(r['status'] for r in group))})
 record['mean_within_case_latency_sd']=statistics.mean(r['latency_sd'] for r in record['per_case'] if r['latency_sd'] is not None) if any(r['latency_sd'] is not None for r in record['per_case']) else None
 result['policies'][policy]=record
output=args.output or args.index.parent/'comparison-statistics.json'
output.write_text(json.dumps(result,indent=2)+'\n')
print('Saved',output)
print(json.dumps({p:{k:v for k,v in r.items() if k not in ['per_case','outcome_failures']} for p,r in result['policies'].items()},indent=2))
