"""Reproducible P17 diagnostic calibration; never investment validation.
Run backend/.venv312/bin/python tools/p17_calibration.py OUTPUT.json from root.
Every P17 incremental p-value/CI is intentionally absent. These worlds probe
null selection optimism and descriptive power, not a validated event estimator.
"""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import numpy as np
from app.research.event_study.incremental import compare


def run(replicates=250):
    results=[]
    for kind in ('iid','ar08','date_cluster','heavy_t3','skew','regime','overlap5','single_date'):
        for effect in (0.,0.5):
            deltas=[];selected_deltas=[];controls=[]
            for seed in range(replicates):
                rng=np.random.default_rng(170000+seed)
                n=400;x=rng.normal(size=n);context=rng.integers(0,2,size=n).astype(float);eps=rng.normal(size=n)
                if kind=='ar08':
                    for i in range(1,n):eps[i]=.8*eps[i-1]+.6*eps[i]
                elif kind=='date_cluster':eps=np.repeat(rng.normal(size=n//8),8)
                elif kind=='heavy_t3':eps=rng.standard_t(3,size=n)/np.sqrt(3)
                elif kind=='skew':eps=rng.exponential(size=n)-1
                elif kind=='regime':eps[200:]*=3
                elif kind=='overlap5':eps=np.convolve(rng.normal(size=n+4),np.ones(5)/np.sqrt(5),mode='valid')
                elif kind=='single_date':eps[:]=rng.normal()
                y=.2+.4*x+effect*context+eps
                rows=[dict(technical_value=float(x[i]),context=float(context[i]),car=float(y[i])) for i in range(n)]
                # Candidates are fake alternative definitions with randomized context,
                # selected on validation only; independent chronological test retained.
                candidates=[rows]
                for _ in range(3):
                    z=rng.integers(0,2,size=n)
                    candidates.append([{**r,'context':float(z[i])} for i,r in enumerate(rows)])
                validation=[compare(r[:200],r[240:320],[])['delta_mse'] for r in candidates]
                chosen=int(np.argmax(validation))
                test=compare(rows[:200],rows[320:400],[seed])
                selected=compare(candidates[chosen][:200],candidates[chosen][320:400],[])
                assert 'p_value' not in test and 'confidence_interval' not in test
                deltas.append(test['delta_mse']);selected_deltas.append(selected['delta_mse']);controls.extend(test['negative_control_delta_mse'])
            results.append(dict(world=kind,effect=effect,replicates=replicates,mean_locked_delta_mse=float(np.mean(deltas)),fraction_positive_delta=float(np.mean(np.array(deltas)>0)),mean_selected_locked_delta=float(np.mean(selected_deltas)),mean_permutation_delta=float(np.mean(controls)),inferential_discoveries=0,inference='UNVERIFIED',p_value=None,confidence_interval=None))
    return {'version':'P17_DIAGNOSTIC_CALIBRATION_V1','seed_base':170000,'replicates_per_cell':replicates,'worlds':len(results)*replicates,'candidate_family':4,'train':[0,199],'validation':[240,319],'locked_test':[320,399],'qualification':'Controlled synthetic mathematical alternatives only. No estimator size or real-market performance is validated; inferential size is controlled by withholding unsupported inference. Positive descriptive deltas are not discoveries. Single-date shared shocks expose pathological concentration.','cells':results}

if __name__=='__main__':Path(sys.argv[1]).write_text(json.dumps(run(),indent=2)+'\n')
