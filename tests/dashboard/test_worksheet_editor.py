from src.dashboard.utils import WORKSHEET_TRANSFORM_OPTIONS, worksheet_transform_options_for


def test_worksheet_transform_options_cover_existing_china_macro_fields():
    assert "close" in WORKSHEET_TRANSFORM_OPTIONS
    assert "SMA" in WORKSHEET_TRANSFORM_OPTIONS
    assert "mtdsum" in WORKSHEET_TRANSFORM_OPTIONS
    assert "ytdsum" in WORKSHEET_TRANSFORM_OPTIONS


def test_worksheet_transform_options_include_common_editable_choices():
    assert "pct_chg" in WORKSHEET_TRANSFORM_OPTIONS
    assert "diff" in WORKSHEET_TRANSFORM_OPTIONS
    assert "EMA" in WORKSHEET_TRANSFORM_OPTIONS


def test_worksheet_transform_options_preserve_existing_custom_fields():
    options = worksheet_transform_options_for([["DS192"], ["close"], ["FUND_FLOW_YTD"]])

    assert "DS192" in options
    assert "FUND_FLOW_YTD" in options
    assert options.count("close") == 1


def test_field_parsing_logic():
    def parse(ticker_field, custom_field, transformation, parameter):
        if ticker_field == "Custom...":
            t_field = str(custom_field).strip() if custom_field else ""
        else:
            t_field = str(ticker_field).strip() if ticker_field else ""
        
        try:
            p_val = int(float(parameter)) if parameter is not None else None
        except (ValueError, TypeError):
            p_val = None
            
        if transformation == "None" or not transformation or not str(transformation).strip():
            if t_field:
                return [t_field]
            return None
        else:
            trans = str(transformation).strip()
            if p_val is not None:
                return [trans, p_val]
            return [trans]

    assert parse('close', '', 'SMA', 22) == ['SMA', 22]
    assert parse('close', '', 'EMA', 10) == ['EMA', 10]
    assert parse('close', '', 'pct_chg', 1) == ['pct_chg', 1]
    assert parse('Custom...', 'DS192', 'None', None) == ['DS192']
    assert parse('close', '', 'None', None) == ['close']
    assert parse('close', '', 'mtdsum', None) == ['mtdsum']
    assert parse('close', '', 'ytdsum', None) == ['ytdsum']
