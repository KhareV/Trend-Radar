#!/usr/bin/env python3
"""Reproducible synthetic P16 estimator validation. No market data or network.
Preregistered: 1000 independent worlds/cell; alpha .05; size tolerance .07,
coverage tolerance .93. Binomial violations tested at .01/cell_count.
Calibration envelope excludes nonstationarity, near unit roots and infinite variance.
"""
from __future__ import annotations
import argparse, json, sys, math
from pathlib import Path
import numpy as np
from scipy.stats import binomtest, t as student_t
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.research.lab.stats import gap_batch_inference, holm, benjamini_yekutieli

PROCESSES = ['normal','t3','t5','ar_negative','ar_02','ar_05','ar_08','ma2','ma4','ma8','garch']
def process(rng, kind, n):
    burn = 1200
    z = rng.normal(size=n+burn)
    if kind.startswith('t'):
        df=int(kind[1:]); return rng.standard_t(df,size=n)*math.sqrt((df-2)/df)
    if kind.startswith('ar'):
        rho={'ar_negative':-.3,'ar_02':.2,'ar_05':.5,'ar_08':.8}[kind]
        x=np.zeros(n+burn)
        for i in range(1,len(x)):x[i]=rho*x[i-1]+math.sqrt(1-rho*rho)*z[i]
        return x[-n:]
    if kind.startswith('ma'):
        h=int(kind[2:]);return np.convolve(z,np.ones(h)/math.sqrt(h),mode='valid')[-n:]
    if kind=='garch':
        x=np.zeros(n+burn);v=1.
        for i in range(1,len(x)):
            v=.05+.05*x[i-1]**2+.9*v;x[i]=math.sqrt(v)*z[i]
        return x[-n:]
    return z[-n:]
def wilson(k,n):
    p=k/n;z=1.95996398454;d=1+z*z/n
    mid=(p+z*z/(2*n))/d;half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return [mid-half,mid+half]
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--worlds',type=int,default=1000);ap.add_argument('--seed',type=int,default=2026110301);ap.add_argument('--output',type=Path,required=True);args=ap.parse_args()
    rows=[]
    for n in (256,512,2048):
        for pi,kind in enumerate(PROCESSES):
            rejected=covered=available=power=negative=0;widths=[];points=[]
            for w in range(args.worlds):
                rng=np.random.default_rng(np.random.SeedSequence([args.seed,n,pi,w]))
                x=process(rng,kind,n);overlap=int(kind[2:]) if kind.startswith('ma') else 1
                a=gap_batch_inference(dict(enumerate(map(float,x))),overlap=overlap, domain="SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS")
                if a['state']!='AVAILABLE':continue
                available+=1;rejected+=a['p_value']<.05;covered+=a['low']<=0<=a['high'];widths.append(a['high']-a['low']);points.append(a['point'])
                # Controlled location alternative +.35 marginal SD: no post-hoc method choice.
                power+=student_t.sf((a['point']+.35)/a['se'],a['df'])<.05
                negative+=student_t.sf((a['point']-.35)/a['se'],a['df'])<.05
            row={'n':n,'process':kind,'worlds':args.worlds,'available':available,'rejections':rejected,'size':rejected/available,'size_wilson95':wilson(rejected,available),'covered':covered,'coverage':covered/available,'coverage_wilson95':wilson(covered,available),'power_shift_035':power/available,'negative_shift_rejection':negative/available,'mean_interval_width':float(np.mean(widths)),'estimator_bias':float(np.mean(points)), 'size_tolerance_violation_p':binomtest(rejected,available,.07,alternative='greater').pvalue,'coverage_tolerance_violation_p':binomtest(covered,available,.93,alternative='less').pvalue}
            rows.append(row);print(n,kind,row['size'],row['coverage'],row['power_shift_035'],flush=True)
    # Full-family simulation: 1000 independent experiments, up to200 configs, shared shocks.
    # Vectorized independent Gaussian batch means give exact marginal t nulls. Production Holm/BY used.
    family=[]
    for corr in (0.,.5,.9):
        for k in (1,10,50,200):
            fwer=fdr=naive=0
            rng=np.random.default_rng(np.random.SeedSequence([args.seed,1701,k,int(corr*100)]))
            for w in range(args.worlds):
                means=math.sqrt(corr)*rng.normal(size=(8,1))+math.sqrt(1-corr)*rng.normal(size=(8,k))
                ts=means.mean(axis=0)/(means.std(axis=0,ddof=1)/math.sqrt(8));ps=student_t.sf(ts,7)
                p={str(i):float(v) for i,v in enumerate(ps)}
                # ten percent unavailable/failed attempts stay in family at p=1.
                for i in range(k):
                    if (w+i)%10==0:p[str(i)]=1.
                naive+=min(p.values())<.05;fwer+=min(holm(p).values())<.05;fdr+=min(benjamini_yekutieli(p).values())<.05
            family.append({'candidates':k,'correlation':corr,'worlds':args.worlds,'naive_any':naive/args.worlds,'holm_fwer':fwer/args.worlds,'by_global_null_fdr':fdr/args.worlds,'holm_wilson95':wilson(fwer,args.worlds), 'by_wilson95':wilson(fdr,args.worlds), 'holm_tolerance_violation_p':binomtest(fwer,args.worlds,.07,alternative='greater').pvalue, 'by_tolerance_violation_p':binomtest(fdr,args.worlds,.07,alternative='greater').pvalue})
    cutoff=.01/(2*len(rows)+2*len(family))
    failures=[{'n':r['n'],'process':r['process']} for r in rows if r['available']!=args.worlds or r['size_tolerance_violation_p']<cutoff or r['coverage_tolerance_violation_p']<cutoff]
    failures += [{'family':r['candidates'],'correlation':r['correlation']} for r in family if r['holm_tolerance_violation_p']<cutoff or r['by_tolerance_violation_p']<cutoff]
    result={'schema':'P16_CALIBRATION_V1','seed':args.seed,'worlds_per_cell':args.worlds,'preregistered_size_tolerance':.07,'preregistered_coverage_tolerance':.93,'familywise_mc_alpha':.01,'cell_binomial_cutoff':cutoff,'estimator_cells':rows,'family_cells':family,'failures':failures,'claims':'Synthetic calibration only within named stationary finite-variance nulls. No market/strategy-performance claim. Family simulation uses exact Gaussian batch nulls, separate from full-engine research tests.'}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,indent=2)+'\n')
    return bool(failures)
if __name__=='__main__':raise SystemExit(main())
