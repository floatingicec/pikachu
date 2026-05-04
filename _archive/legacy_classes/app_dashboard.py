# -*- coding: utf-8 -*-
"""
Created on Sun Mar 23 03:23:58 2025

@author: carso
"""
#architect..
#Country group->country code-> bbgdict->
#indictor -> x/y



import api_bloomberg as bw

# Dictionary 1: Asia
Asia = {
    "CN": "China",
    "HK": "Hong Kong",
    "IN": "India",
    "ID": "Indonesia",
    "JP": "Japan",
    "KZ": "Kazakhstan",
    "MY": "Malaysia",
    "PK": "Pakistan",
    "PH": "Philippines",
    "SG": "Singapore",
    "KR": "South Korea",
    "LK": "Sri Lanka",
    "TH": "Thailand",
    "VN": "Vietnam"
}
Asia_ED = {
    "CN": {  # China
        "GDP": "CNGDPYOY Index",
        "IND": "CN IP CYOY Index",
        "UNE": "CN UERATE Index",
        "CPI": "CN CPI CYOY Index",
        "RET": "CN RSTH CYOY Index",
        "BUD": "CN BOBGDP Index",
        "DEB": "CN GGDGDP Index",
        "CUR": "CN CACCNGDP Index",
        "FXR": "CN FXRES Index"
    },
    "HK": {  # Hong Kong
        "GDP": "HK GDP CYOY Index",
        "IND": "HK IP CYOY Index",
        "UNE": "HK UERATE Index",
        "CPI": "HK CPI CYOY Index",
        "RET": "HK RSTH CYOY Index",
        "BUD": "HK BOBGDP Index",
        "DEB": "HK GGDGDP Index",
        "CUR": "HK CACCNGDP Index",
        "FXR": "HK FXRES Index"
    },
    "IN": {  # India
        "GDP": "IN GDP CYOY Index",
        "IND": "IN IP CYOY Index",
        "UNE": "IN UERATE Index",
        "CPI": "IN CPI CYOY Index",
        "RET": "IN RSTH CYOY Index",
        "BUD": "IN BOBGDP Index",
        "DEB": "IN GGDGDP Index",
        "CUR": "IN CACCNGDP Index",
        "FXR": "IN FXRES Index"
    },
    "ID": {  # Indonesia
        "GDP": "ID GDP CYOY Index",
        "IND": "ID IP CYOY Index",
        "UNE": "ID UERATE Index",
        "CPI": "ID CPI CYOY Index",
        "RET": "ID RSTH CYOY Index",
        "BUD": "ID BOBGDP Index",
        "DEB": "ID GGDGDP Index",
        "CUR": "ID CACCNGDP Index",
        "FXR": "ID FXRES Index"
    },
    "JP": {  # Japan
        "GDP": "JP GDP CYOY Index",
        "IND": "JP IP CYOY Index",
        "UNE": "JP UERATE Index",
        "CPI": "JP CPI CYOY Index",
        "RET": "JP RSTH CYOY Index",
        "BUD": "JP BOBGDP Index",
        "DEB": "JP GGDGDP Index",
        "CUR": "JP CACCNGDP Index",
        "FXR": "JP FXRES Index"
    },
    "KZ": {  # Kazakhstan
        "GDP": "KZ GDP CYOY Index",
        "IND": "KZ IP CYOY Index",
        "UNE": "KZ UERATE Index",
        "CPI": "KZ CPI CYOY Index",
        "RET": "KZ RSTH CYOY Index",
        "BUD": "KZ BOBGDP Index",
        "DEB": "KZ GGDGDP Index",
        "CUR": "KZ CACCNGDP Index",
        "FXR": "KZ FXRES Index"
    },
    "MY": {  # Malaysia
        "GDP": "MY GDP CYOY Index",
        "IND": "MY IP CYOY Index",
        "UNE": "MY UERATE Index",
        "CPI": "MY CPI CYOY Index",
        "RET": "MY RSTH CYOY Index",
        "BUD": "MY BOBGDP Index",
        "DEB": "MY GGDGDP Index",
        "CUR": "MY CACCNGDP Index",
        "FXR": "MY FXRES Index"
    },
    "PK": {  # Pakistan
        "GDP": "PK GDP CYOY Index",
        "IND": "PK IP CYOY Index",
        "UNE": "PK UERATE Index",
        "CPI": "PK CPI CYOY Index",
        "RET": "PK RSTH CYOY Index",
        "BUD": "PK BOBGDP Index",
        "DEB": "PK GGDGDP Index",
        "CUR": "PK CACCNGDP Index",
        "FXR": "PK FXRES Index"
    },
    "PH": {  # Philippines
        "GDP": "PH GDP CYOY Index",
        "IND": "PH IP CYOY Index",
        "UNE": "PH UERATE Index",
        "CPI": "PH CPI CYOY Index",
        "RET": "PH RSTH CYOY Index",
        "BUD": "PH BOBGDP Index",
        "DEB": "PH GGDGDP Index",
        "CUR": "PH CACCNGDP Index",
        "FXR": "PH FXRES Index"
    },
    "SG": {  # Singapore
        "GDP": "SG GDP CYOY Index",
        "IND": "SG IP CYOY Index",
        "UNE": "SG UERATE Index",
        "CPI": "SG CPI CYOY Index",
        "RET": "SG RSTH CYOY Index",
        "BUD": "SG BOBGDP Index",
        "DEB": "SG GGDGDP Index",
        "CUR": "SG CACCNGDP Index",
        "FXR": "SG FXRES Index"
    },
    "KR": {  # South Korea
        "GDP": "KR GDP CYOY Index",
        "IND": "KR IP CYOY Index",
        "UNE": "KR UERATE Index",
        "CPI": "KR CPI CYOY Index",
        "RET": "KR RSTH CYOY Index",
        "BUD": "KR BOBGDP Index",
        "DEB": "KR GGDGDP Index",
        "CUR": "KR CACCNGDP Index",
        "FXR": "KR FXRES Index"
    },
    "LK": {  # Sri Lanka
        "GDP": "LK GDP CYOY Index",
        "IND": "LK IP CYOY Index",
        "UNE": "LK UERATE Index",
        "CPI": "LK CPI CYOY Index",
        "RET": "LK RSTH CYOY Index",
        "BUD": "LK BOBGDP Index",
        "DEB": "LK GGDGDP Index",
        "CUR": "LK CACCNGDP Index",
        "FXR": "LK FXRES Index"
    },
    "TH": {  # Thailand
        "GDP": "TH GDP CYOY Index",
        "IND": "TH IP CYOY Index",
        "UNE": "TH UERATE Index",
        "CPI": "TH CPI CYOY Index",
        "RET": "TH RSTH CYOY Index",
        "BUD": "TH BOBGDP Index",
        "DEB": "TH GGDGDP Index",
        "CUR": "TH CACCNGDP Index",
        "FXR": "TH FXRES Index"
    },
    "VN": {  # Vietnam
        "GDP": "VN GDP CYOY Index",
        "IND": "VN IP CYOY Index",
        "UNE": "VN UERATE Index",
        "CPI": "VN CPI CYOY Index",
        "RET": "VN RSTH CYOY Index",
        "BUD": "VN BOBGDP Index",
        "DEB": "VN GGDGDP Index",
        "CUR": "VN CACCNGDP Index",
        "FXR": "VN FXRES Index"
    }
}
# Dictionary 2: Europe
Europe = {
    "AT": "Austria",
    "BE": "Belgium",
    "BG": "Bulgaria",
    "HR": "Croatia",
    "CZ": "Czech Republic",
    "EE": "Estonia",
    "FI": "Finland",
    "FR": "France",
    "DE": "Germany",
    "GR": "Greece",
    "HU": "Hungary",
    "IE": "Ireland",
    "IT": "Italy",
    "LV": "Latvia",
    "LT": "Lithuania",
    "NL": "Netherlands",
    "NO": "Norway",
    "PL": "Poland",
    "PT": "Portugal",
    "RO": "Romania",
    "SK": "Slovakia",
    "SI": "Slovenia",
    "ES": "Spain",
    "SE": "Sweden",
    "CH": "Switzerland",
    "GB": "United Kingdom"
}

# Dictionary 3: G20
G20 = {
    "AR": "Argentina",
    "AU": "Australia",
    "BR": "Brazil",
    "CA": "Canada",
    "CN": "China",
    "FR": "France",
    "DE": "Germany",
    "IN": "India",
    "ID": "Indonesia",
    "IT": "Italy",
    "JP": "Japan",
    "MX": "Mexico",
    "RU": "Russia",
    "SA": "Saudi Arabia",
    "ZA": "South Africa",
    "KR": "South Korea",
    "TR": "Turkey",
    "GB": "United Kingdom",
    "US": "United States"
}

# Dictionary 4: North America
NAmerica = {
    "CA": "Canada",
    "MX": "Mexico",
    "US": "United States"
}

# Dictionary 5: Latin America
Latam = {
    "AR": "Argentina",
    "BR": "Brazil",
    "CL": "Chile",
    "CO": "Colombia",
    "PE": "Peru"
}

# Dictionary 6: CEEMEA
CEEMEA = {
    "BG": "Bulgaria",
    "HR": "Croatia",
    "CZ": "Czech Republic",
    "EG": "Egypt",
    "EE": "Estonia",
    "HU": "Hungary",
    "IL": "Israel",
    "KZ": "Kazakhstan",
    "LV": "Latvia",
    "LT": "Lithuania",
    "NG": "Nigeria",
    "PL": "Poland",
    "RO": "Romania",
    "RU": "Russia",
    "SA": "Saudi Arabia",
    "SK": "Slovakia",
    "SI": "Slovenia",
    "ZA": "South Africa",
    "TR": "Turkey"
}
China={
    "GDP": {
        "GDPCUR": "CNNGPC$ Index",
        "BLMGDP": "CHBNINDX Index",
        "GDPYOY": "CNGDPYOY Index",
        "GDPQOQ": "CNGDPQOQ Index",
        "GDPQOA": "CGGDPQOA Index",
        "PRIMRY": "CNGDPRMY Index",
        "SECOND": "CNGDSECY Index",
        "TERTRY": "CNGDTERY Index",
        "GDPDEF": "CGGDPDEF Index"
    },
    "INDU": {
        "VALADD": "CZINIOY Index",
        "VALMOM": "CHVAIOM Index",
        "STOWND": "CHVASTEY Index",
        "JSTOCK": "CHVASHY Index",
        "FOREIG": "CHVAFORY Index",
        "PRSALE": "CNPRPRSY Index",
        "TPROFT": "CNPRTTLY Index",
        "INVENT": "CNPRINVY Index"
    },
    "FAI": {
        "EXRURA": "CNFAYOY Index",
        "EXMOMM": "CNFAMOM Index",
        "EXR3MM": "CNFQFA3M Index",
        "MAN3MM": "CNFQMF3M Index",
        "REA3MM": "CNFQRE3M Index",
        "STA3MM": "CNFQST3M Index"
    },
    "CONS": {
        "RETAIL": "CRETCYOY Index",
        "RSVALM": "CNRSCMOM Index",
        "REALRS": "CRETRYOY Index",
        "CONFID": "CHCSCONF Index",
        "AUTOSL": "CNVSPSGY Index"
    },
    "TRAD": {
        "EXPTYO": "CNFREXPY Index",
        "IMPTYO": "CNFRIMPY Index",
        "EXPMOMM": "CNTSEMOM Index",
        "IMPMOMM": "CNTSIMOM Index",
        "TRDBAL": "CNFRBAL$ Index",
        "SKOREA": "KOEXTOTY Index",
        "EXPTOU": "CHEXUSY Index",
        "EXPTOE": "CHEXEUY Index",
        "EXPTOJ": "CHEXJPY Index",
        "EXTOAJ": "CNTXXAJY Index",
        "EXTORW": "CNTXXRWY Index",
        "TRBUSMM": "CNTXUS Index",
        "TRBEUMM": "CNTXEU Index",
        "TRBJAPM": "CNTXJP Index",
        "TRBAJXM": "CNTXASXJ Index",
        "TRBROWM": "CNTXROW Index",
        "EXPWORL": "CNTXCNW Index"
    },
    "EXBA": {
        "CURRAC": "CHCURENT Index",
        "CACGDP": "EHCACN Index",
        "CAPACC": "CHCUFA Index",
        "CAFAGD": "CGGDCFG Index",
        "FOREXR": "CNGFOREX Index",
        "USTRES": "HOLDCH Index",
        "ESTCAP": "CNNMHTMY Index"
    },
    "BUSI": {
        "MANPMI": "CPMINDX Index",
        "NEXPMP": "CPMINEXO Index",
        "NORDPM": "CPMINORD Index",
        "OUTPMP": "CPMIPROD Index",
        "STKFGS": "CPMIIFGS Index",
        "INVRAW": "CPMIIRAM Index",
        "INPRIC": "CPMIPRXP Index",
        "EMPPMI": "CPMIEMPL Index",
        "NMANPM": "CPMINMAN Index",
        "HSBCMN": "MPMICNMA Index",
        "HSBCSV": "MPMICNSA Index",
        "ISMUSM": "NAPMPMI Index",
        "IFOPAG": "GRIFPBUS Index",
        "SKMANB": "KOBSACSA Index",
        "JMMAJP": "SEASPMI Index"
    },
    "INFL": {
        "CPIYOY": "CNCPIYOY Index",
        "CPIMOMM": "CNCPIMOM Index",
        "CPIFOO": "CNCPIFY Index",
        "FOODTR": "CHBGFCPI Index",
        "CPINFD": "CNCPNFY Index",
        "CPIRES": "CNCPIRY Index",
        "PPIYOY": "CHEFTYOY Index",
        "PORKWP": "CNPORKWH Index",
        "PPIMOMM": "CHEFMOM Index",
        "USIMPC": "IMPCCHI Index"
    },
    "REES": {
        "FLRSPC": None,
        "RESBSO": "CHHESOR3 Index",
        "NSWRES": "CHHENWR3 Index",
        "UCONRE": "CHHESPR3 Index",
        "COMPRE": "CHHECOR3 Index",
        "CT30TR": "CHHECRGF Index",
        "CT70AVG": "CHHEAVG Index",
        "FIRTIE": "CHHEFTC Index",
        "SECTIE": "CHHESTC Index",
        "THIRTIE": "CHHETTC Index",

        "CT30AV": "CHHECRIC Index",
        "FIRTCY": "CHHECR1 Index",
        "SECTCY": "CHHECR2 Index"
    },
    "FINA": {
        "AFASYS": "CNLNASF Index",
        "RENBNK": "CNLNRMBL Index",
        "FOREXB": "CNLNFORL Index",
        "UNDISC": "CNLNUNBA Index",
        "ENTRST": "CNLNENLO Index",
        "TRSTLO": "CNLNTRLO Index",
        "NETFIN": "CNLNNFCB Index",
        "DOMNON": "CNLNDNFS Index",
        "NPLRAT": "CNNPTT% Index",
        "NPLTOT": "CNNPTT Index",
        "BANKLD": "CNLILDR% Index",
        "BCAPAD": "CNADCAR Index",
        "BT1CAP": "CNADTCAR Index",
        "M2GDP": "CGGDM2G Index",
        "OUTCHS": "CNLZOCSB Index",
        "OUTCHY": "CNLZOCSY Index",
        "OUTCHF": "CNLZFGDP Index",
        "CHDSGD": "CNLZRGDP Index"
    },
    "POLI": {
        "HOSAVD": "CNDR1Y Index",
        "INRB7D": "RP07 Index",
        "CNYIRS": "CCSWO1 CMPN Curncy",
        "SHIBOR": "SHBAON5 Index",
        "REQDEP": "CHRRDEP Index",
        "PBOCON": "PBOCNET Index",
        "BNKEXC": "CNLIERR% Index",
        "Y10GBD": "GCNY10YR Index",
        "M2YOYP": "CNMSM2 Index",
        "MONCON": "CHBGMCI Index",
        "FISEXP": "CHGETTL Index",
        "FISREV": "CHGRTTL Index",
        "BALGRE": "CHGFMTTL Index"
    },
    "MARK": {
        "CNYSPT": "CNY Curncy",
        "CNYYOYP": "CNY Curncy",
        "CNYNDF": "CCN+12M Curncy",
        "2016FC": "FCUSCN Q416 Index",
        "CFETSU": "CNYMUSD Index",
        "CNHSPT": "CNH Curncy",
        "REERBR": "BISBCNR Index",
        "SHCOMP": "SHCOMP Index",
        "SZCOMP": "SZCOMP Index",
        "SHS300": "SHSZ300 Index",
        "HSHKNG": "HSI Index",
        "MSCICH": "MXCN Index"
    },
    "REAI": {
        "RELACT": "CHBGRAI Index",
        "REOLDA": "CHBGRAIO Index",
        "RELNEW": "CHBGRAIN Index",
        "AIOPMOM": "TSIPIO62 Index",
        "ELTOTE": "CZINTLY Index",
        "CRSTIO": "CZINCRSY Index",
        "CEMIOY": "CZINCEME Index",
        "ELECOY": "CZINELEC Index",
        "AIRPAS": "CHTPPVCY Index",
        "RAILFW": "CHTPFR1Y Index",
        "SEAPOR": "CHTPCRGY Index",
        "LKIQIN": "CLKQINDX Index"
    },
    "LEAD": {
        "OECDCO": "OECNA035 Index"
    },
    "LABR": {
        "EMPLYPM": "CPMIEMPL Index",
        "LABMSD": "CNLMDAR Index"
    }
}
USA={
    "GDP": {
        "RGDPQQ": "GDP CQOQ Index",
        "RGDPYY": "GDP CYOY Index",
        "PCONQQ": "GDPCTOT% Index",
        "PINVQQ": "GPDITOC% Index",
        "GOVTQQ": "GPGSTOC% Index",
        "CHGINV": "RGCDCIPI Index",
        "NGDPBN": "GDP CUR$ Index",
        "NGDPYY": "GDP CURY Index",
        "GDPPQQ": "GDP PIQQ Index",
        "PCEQCE": "GDPCPCEC Index"
    },
    "INFL": {
        "CPIYY": "CPI YOY Index",
        "CPIXYY": "CPI XYOY Index",
        "PCEYY": "PCE DEFY Index",
        "PCECYY": "PCE CYOY Index",
        "CPIMOM": "CPI CHNG Index",
        "CPIXMM": "CPUPXCHG Index"
    },
    "PROD": {
        "PPMOFD": "FDIDFDMO Index",
        "PPMOFX": "FDIDSGMO Index",
        "PPYOFD": "FDIUFDYO Index",
        "PPYOFX": "FDIUSGYO Index"
    },
    "LABR": {
        "UNEMP": "USURTOT Index",
        "UNDER": "USUDMAER Index",
        "CNFPMM": "NFP TCH Index",
        "CPPRMM": "NFP PCH Index",
        "CNMPMM": "USMMMNCH Index",
        "AWHPAP": "AWH TOTL Index",
        "AWHNFP": "USWHTOT Index",
        "TOTEMP": "USEMTOT Index",
        "NETEMP": "USEMNCHG Index",
        "EMPLPO": "USERTOT Index",
        "NFPDIF": "EMDINP1M Index",
        "JOLTOY": "JOLTOPEN Index",
        "JOLTHI": "JOLTHIRS Index",
        "JOLTSP": "JOLTSEPS Index",
        "CHALYY": "CHALYOY% Index",
        "ADPCHG": "ADP CHNG Index",
        "AVGEYY": "USHEYOY Index",
        "AVGEEM": "USHETOT% Index",
        "ECIYY": "ECI YOY Index",
        "ULCQOQ": "COSTNFR% Index",
        "PRDNFR": "PRODNFR% Index"
    },
    "EACT": {
        "IPYOY": "IP  YOY Index",
        "IPMOM": "IP  CHNG Index",
        "CPUTI": "CPTICHNG Index",
        "FACTOM": "TMNOCHNG Index",
        "DGDOYY": "DGNOYOY Index",
        "DGDOMM": "DGNOCHNG Index",
        "BINVM": "MTIBCHNG Index",
        "WINVM": "MWINCHNG Index",
        "TIB2TB": "MGT2TB Index",
        "MIB2MA": "MGT2MA Index",
        "WIB2WH": "MGT2WH Index",
        "DIB2WD": "MGT2WHDU Index",
        "RIB2RE": "MGT2RE Index"
    },
    "NBER": {
        "IPIXXX": "IP Index",
        "RMTSUD": "MTSLRL$ Index",
        "AGWHIX": "AGWHTOTL Index",
        "PAYEMP": "NFP T Index",
        "HHEMPL": "USEMTOT Index",
        "RPIDSP": "PIDSPINX Index"
    },
    "BUCO": {
        "ISMMANU": "NAPMPMI Index",
        "ISMNMAN": "NAPMNMI Index",
        "ISMPRIP": "NAPMPRIC Index",
        "MPMICC": "MPMIUSCA Index",
        "MPMICM": "MPMIUSMA Index",
        "MPMICS": "MPMIUSSA Index",
        "CFNAI": "CFNAI Index",
        "CFNAIA": "CFNAIMA3 Index",
        "PHIBUS": "OUTFGAF Index",
        "EMPMB": "EMPRGBCI Index",
        "RCHFMI": "RCHSINDX Index",
        "MNCHBB": "CHPMINDX Index",
        "MILWPM": "MAPMINDX Index"
    },
    "FEDL": {
        "TIGHTCI": "SLDETIGT Index",
        "TIGHTSM": "SLDETGTS Index",
        "INCRGL": "SLDESPRD Index",
        "INCRSM": "SLDESPDS Index",
        "STRONGL": "SLDEDEMD Index",
        "STRONGS": "SLDEDEMS Index",
        "TIGHTSB": "SDRMTGTS Index",
        "STRONGSD": "SDRMDEMS Index",
        "TIGHTCC": "SDCLTGTC Index",
        "INCRWIL": "SDCLCON Index"
    },
    "LEAD": {
        "OECDLIND": "OEUSKLAR Index",
        "OECDLYYC": "OEUSKLAP Index",
        "CBLEADTO": "LEI TOTL Index",
        "CBLEADYY": "LEI YOY Index",
        "CBLEADMC": "LEI CHNG Index"
    },
    "LEADCOMP": {
        "AVGWEEK": "LEI AVGW Index",
        "JOBCLES": "LEI WKIJ Index",
        "MFGCNG": "LEI NWCN Index",
        "ISMNWOD": "NAPMNEWO Index",
        "MFGNONDC": "LEI MNO Index",
        "BLDPERS": "LEI BP Index",
        "STPRICES": "LEI STKP Index",
        "LDGCRDX": "LEI LCI Index",
        "TY10YFFS": "LEI IRTE Index",
        "AVGCNSEXP": "LEI ACE Index"
    },
    "HSMR": {
        "HS2000S": "NHSPSTOT Index",
        "BP2000S": "NHSPATOT Index",
        "NHS2000S": "NHSLTOT Index",
        "EXHS200S": "ETSLTOTL Index",
        "EXHSMM": "ETSLMOM Index",
        "PHSM200S": "USPHTMOM Index",
        "NAHBHMI": "USHBMIDX Index",
        "MRTDQPC": "DLQTDLQT Index",
        "SPCS20HY": "SPCS20Y% Index",
        "HFHAPIM": "HPIMMOM% Index"
    },
    "RETS": {
        "RSMOM20": "RSTAMOM Index",
        "RSAXMOM": "RSTAXMOM Index",
        "RSYOY20": "RSTAYOY Index",
        "RSAXYOY": "RSTAXYOY Index",
        "TVSM200S": "SAARTOTL Index"
    },
    "CONFD": {
        "CBCONF": "CONCCONF Index",
        "UOMCON": "CONSSENT Index"
    },
    "PERS": {
        "PITLYY": "PITLYOY Index",
        "PITLMM": "PITLCHNG Index",
        "PCECHY": "PCE CHY% Index",
        "PCECHN": "PCE CHNC Index",
        "PIDSDPS": "PIDSDPS Index",
        "CICRTOT": "CICRTOT Index"
    },
    "EXTS": {
        "CACABAL": "USCABAL Index",
        "TBAL20S": "USTBTOT Index",
        "EXP200S": "USTBEXP Index",
        "IMP200S": "USTBIMP Index",
        "EXPYOY": "USTBEXPY Index",
        "IMPYOY": "USTBIMPY Index",
        "IMPIYYP": "IMP1YOY% Index",
        "IMPIMMM": "IMP1CHNG Index",
        "NLTTICF": "FRNTTOTL Index",
        "TNTTICF": "FRNTTNET Index"
    },
    "GOVS": {
        "GVBTBAL": "FDDSSD Index",
        "GVBTGPD": "FDDSGDP Index",
        "TPDTOTL": "DEBPTOTL Index",
        "TNMDEBT": "DEBPNMRK Index",
        "TMDEBT2": "DEBPMARK Index",
        "BILLS2": "DEBPBILL Index",
        "NOTES": "DEBPNOTE Index",
        "BONDS2": "DEBPBOND Index",
        "TIPSDEB": "DEBPINNT Index"
    },
    "MONS": {
        "MONB20S": "ARDIMONY Index",
        "MONBYY": "ARDIMOYY Index",
        "M1YOYP": "M1% YOY Index",
        "M2YOYP": "M2% YOY Index"
    }
}
