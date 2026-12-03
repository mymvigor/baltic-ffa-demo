"""Paired observed prices and trailing, within-delivery statistical intervals."""
import numpy as np
import pandas as pd


def difference(a,b):
    index=a.index.union(b.index)
    result=a.reindex(index).copy();other=b.reindex(index)
    result['price']=result.price-other.price
    tags=pd.concat([result.segment.ffill(),other.segment.ffill()],axis=1)
    result['segment']=tags.ne(tags.shift()).any(axis=1).cumsum()
    result['kind']='Derived'
    result['Reference observed']=other['Observed'] if 'Observed' in other else other.index.strftime('%d %b %Y')
    return result


def intervals(data,window=60,method='Standard deviation'):
    result=data.copy()
    for column in ('mean','upper','lower','samples'):result[column]=np.nan
    for _,part in result.groupby('segment',sort=False):
        valid=part.price.dropna();rolling=valid.rolling(window,min_periods=window)
        result.loc[valid.index,'samples']=np.minimum(np.arange(1,len(valid)+1),window)
        result.loc[valid.index,'mean']=rolling.mean()
        if method=='Quantiles':lo,hi=rolling.quantile(.05),rolling.quantile(.95)
        else:
            sd=rolling.std(ddof=0);lo,hi=rolling.mean()-2*sd,rolling.mean()+2*sd
        result.loc[valid.index,'lower']=lo;result.loc[valid.index,'upper']=hi
    return result
