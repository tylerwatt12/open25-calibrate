from open25_cal.view import cells,row_status,GREEN,ORANGE,GRAY


def test_tx_cue_uses_hz_independent_of_display_units():
    row={'known_hz':433450000,'accepted':True,'current_offset_hz':173,'current_ppm':.3991}
    for unit in ('PPM','Hz'):
        assert cells(row,False,0,True,unit)[4]=='↓'
    assert row_status(row,False,0,True)==('↓',ORANGE,'Lower TX offset by 173 Hz.')
    row['current_offset_hz']=-173
    assert row_status(row,False,0,True)[0]=='↑'
    row['current_offset_hz']=100
    assert row_status(row,False,0,True)[0:2]==('✓',GREEN)
    assert row_status(row,False,0,False)[0:2]==('○',GRAY)


def test_held_reading_age_is_time_since_valid_capture():
    row={'known_hz':433450000,'accepted':False,'elapsed_seconds':5,'raw_hz':433450010}
    assert cells(row,False,17,False)[4]=='— 12 s'
    assert '12 s ago' in row_status(row,False,17,False)[2]


def test_reference_exclusion_and_sync_ber_meaning():
    row={'known_hz':771831250,'accepted':True,'used_for_correction':False,'average_sync_ber':.0125}
    assert cells(row,True,0,True)[3:]==['1.25%','◇']
    assert 'Excluded' in row_status(row,True,0,True)[2]
