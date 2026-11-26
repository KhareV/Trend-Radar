#!/usr/bin/env python3
"""Out-of-domain tail attacks and confidence-level validation for P16. No network/data.
Raw skew/rare-loss failure is preserved, not relabelled a calibrated success.
The executable gate requires UNVERIFIED to withhold each unsupported case.
"""
import sys,json,math,argparse
from pathlib import Path
import numpy as np
from scipy.stats import t as student_t,binomtest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.research.lab.stats import gap_batch_inference
DOMAIN='SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS'
def main():
    a=argparse.ArgumentParser();a.add_argument('--output',type=Path,required=True);args=a.parse_args()
    rows=[];levelrows=[];failed=[]
    for n in (256,512,2048):
        for kind in ('exponential','negative_exponential','lognormal','negative_lognormal','rare_loss_01','rare_loss_02'):
            reject=cover=withheld=0
            for w in range(1000):
                rng=np.random.default_rng(np.random.SeedSequence([2026110317,n,w]))
                if 'exponential' in kind:x=rng.exponential(size=n)-1
                elif 'lognormal' in kind:x=(rng.lognormal(0,1,size=n)-np.exp(.5))/np.sqrt((np.e-1)*np.e)
                else:
                    p=.01 if kind.endswith('01') else .02;x=rng.normal(0,.01,size=n)+(p-(rng.random(n)<p))/math.sqrt(p*(1-p))
                if kind.startswith('negative'):x=-x
                obs=dict(enumerate(map(float,x)))
                raw=gap_batch_inference(obs,domain=DOMAIN);safe=gap_batch_inference(obs)
                reject+=raw['p_value'] is not None and raw['p_value']<.05
                cover+=raw['low'] is not None and raw['low']<=0<=raw['high']
                withheld+=safe['p_value'] is None and safe['low'] is None and safe['reason']=='INFERENCE_DOMAIN_UNVERIFIED'
            rows.append({'n':n,'process':kind,'worlds':1000,'raw_unqualified_size':reject/1000,'raw_unqualified_coverage':cover/1000,'default_domain_withheld':withheld,'supported_domain':False})
            if withheld!=1000:failed.append({'n':n,'kind':kind,'reason':'UNSUPPORTED_DOMAIN_NOT_WITHHELD'})
            print(n,kind,reject/1000,cover/1000,withheld,flush=True)
        for level in (.8,.9,.95,.99):
            covered=0
            for w in range(1000):
                rng=np.random.default_rng(np.random.SeedSequence([2026110318,n,w]));obs=dict(enumerate(map(float,rng.normal(size=n))))
                r=gap_batch_inference(obs,level=level,domain=DOMAIN);covered+=r['low']<=0<=r['high']
            pv=binomtest(covered,1000,max(0,level-.02),alternative='less').pvalue
            levelrows.append({'n':n,'level':level,'worlds':1000,'coverage':covered/1000,'tolerance_violation_p':pv})
            if pv<.01/12:failed.append({'n':n,'level':level,'reason':'COVERAGE_LEVEL_GATE'})
    result={'schema':'P16_STRESS_V1','seed_tail':2026110317,'seed_levels':2026110318,'worlds_per_cell':1000,'tail_cells':rows,'normal_level_cells':levelrows,'failures':failed,'verdict':'UNSUPPORTED rare-loss/skew raw estimator failures require the default UNVERIFIED gate. Conditional examples require an explicit synthetic-domain assumption, not inferred symmetry.'}
    args.output.write_text(json.dumps(result,indent=2)+'\n');return bool(failed)
if __name__=='__main__':raise SystemExit(main())
