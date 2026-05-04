# -*- coding: utf-8 -*-
"""
Created on Sat Dec 12 17:36:56 2020

@author: Jason
"""


def Z_score(df,z_score_period):
    return (df - df.dropna().rolling(z_score_period).mean()) / df.dropna().rolling(z_score_period).std()