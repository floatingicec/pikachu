import numpy as np

def np_shift(np_array: np.array, n: int, fill=np.nan):
    e = np.empty_like(np_array)
    if n >= 0:
        #0 to 4 pos fill with nan
        e[:n] = fill
        #position 4 onwards filled with orig array 0 to len - 4
        e[n:] = np_array[:-n]
    else:
        # if n if -4
        # end of array filled with nan
        e[n:] = fill
        # position 0 to -4 filled with array 4 to end
        e[:n] = np_array[-n:]
    return e


def td_cd(high:list,low:list,close: list) -> [np.array,np.array]:
    shift_const: int = 4
    cd_const: int = 2
    
    high_np= np.array(high)
    low_np=np.array(low)
    close_np = np.array(close)
    
    close_shift = np_shift(close_np, shift_const, 0)
    np.seterr(invalid='ignore')
    compare_array = close_np > close_shift
    TDSetup = np.empty(len(close_np), int)
    
    high_shift = np_shift(high_np,cd_const,0)
    cd_high = high_np >= high_shift
    low_shift = np_shift(low_np,cd_const,0)
    cd_low = low_np <= low_shift
    TD_CD = np.zeros(len(close_np), int)
    # TD Setup
    counting_number: int = 0
    for i in range(len(close_np)):
        if np.isnan(close_shift[i]):
            TDSetup[i] = 0
        else:#cap at 9
            compare_bool = compare_array[i]
            if compare_bool:
                if counting_number >= 0:
                    counting_number += (1 - (counting_number // 9))
                else:
                    counting_number = 1
            else:
                if counting_number <= 0:
                    counting_number -= (1 - (counting_number  // -9))
                else:
                    counting_number = -1
            TDSetup[i] = counting_number
    # TD Countdown
            #13 count need to have a lower low than 8 count
    #counting_number = 0
    i=0
    while i < len(close_np):
        if TDSetup[i] < 9 and TDSetup[i] > -9:
            TD_CD[i]=0
            i+=1
            continue
    
        if TDSetup[i] == 9:
            while not cd_high[i] and i < len(close_np):
                TD_CD[i] = 0
                i+=1
            TD_CD[i]=1    
            up_c = 1
            i+=1
            while up_c < 13 and i < len(close_np):
                if cd_high[i]:
                    up_c +=1
                    TD_CD[i]=up_c
                i+=1
        if TDSetup[i] == -9:
            while not cd_low[i] and i < len(close_np):
                TD_CD[i] = 0
                i+=1
            TD_CD[i]=-1    
            dn_c = -1
            i+=1
            while dn_c > -13 and i < len(close_np):
                if cd_low[i]:
                    dn_c -=1
                    TD_CD[i]=dn_c
                i+=1
    return [TDSetup,TD_CD]

def td_sequential(close: list) -> np.array:
    shift_const: int = 4
    close_np = np.array(close)
    close_shift = np_shift(close_np, shift_const, 0)
    np.seterr(invalid='ignore')
    compare_array = close_np > close_shift
    result = np.empty(len(close_np), int)
    counting_number: int = 0
    for i in range(len(close_np)):
        if np.isnan(close_shift[i]):
            result[i] = 0
        else:#cap at 9
            compare_bool = compare_array[i]
            if compare_bool:
                if counting_number >= 0:
                    counting_number += (1 - (counting_number // 9))
                else:
                    counting_number = 1
            else:
                if counting_number <= 0:
                    counting_number -= (1 - (counting_number  // -9))
                else:
                    counting_number = -1
            result[i] = int(counting_number)
    return result.astype(int)




def calculate_TD_indicator(df):
    td_countdown = 0
    td_buy_setup = 0
    td_sell_setup = 0
    td_buy_setup_completed = False
    td_sell_setup_completed = False
    td_buy_signal = []
    td_sell_signal = []

    for i, row in df.iterrows():
        ##if i > 0:
        if row['Close'] > df.loc[i-1, 'Close']:
            td_countdown += 1
        else:
            td_countdown = 0

        if td_countdown == 9:
            if not td_sell_setup_completed and row['Close'] < df.loc[i-4, 'Close']:
                td_sell_setup = 1
                td_sell_setup_completed = True
            elif not td_buy_setup_completed and row['Close'] > df.loc[i-4, 'Close']:
                td_buy_setup = 1
                td_buy_setup_completed = True
            else:
                td_sell_setup = 0
                td_buy_setup = 0
                td_sell_setup_completed = False
                td_buy_setup_completed = False
                td_countdown = 0

        td_buy_signal.append(td_buy_setup)
        td_sell_signal.append(td_sell_setup)

    df['TD Buy Signal'] = td_buy_signal
    df['TD Sell Signal'] = td_sell_signal

    return df