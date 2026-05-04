# -*- coding: utf-8 -*-
"""
Created on Sat Dec 12 17:11:03 2020

@author: Jason
"""


def set_style(df):
    styles = [
    dict(selector="tr", props=[("font-size", "100%"),
                               ("text-align", "right")]),
    dict(selector="td", props=[("width","300px")]),
    dict(selector="th", props=[("font-size", "75%"),
                               ("text-align", "right")]),
    dict(selector="caption", props=[("caption-side", "top")])
    ]

    output = df.style.set_table_styles(styles).background_gradient(cmap='viridis', low=.5, high=0).set_precision(2)
    return output