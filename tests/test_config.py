from pathlib import Path
import pytest
from open25_cal.config import Config, load, save

def test_gui_lists_roundtrip_empty_and_edited(tmp_path):
    path=tmp_path/'calibration.conf';c=Config();save(path,c)
    assert load(path)==c
    c.add('references','771.83125');c.add('references','852.4');c.add('carriers','433.45')
    c.gain=14.4;c.ppm=-.123456
    save(path,c);assert load(path)==c
    assert '[REFERENCE CONTROLS]\n771.83125\n852.4' in path.read_text()
    c.references.pop(0);save(path,c);assert load(path).references==c.references
    assert not list(tmp_path.glob('*.tmp'))

def test_bad_frequency_does_not_change_list():
    c=Config();c.add('references','771.83125')
    for value in ['nan','inf','0','abc','771.831250']:
        with pytest.raises(ValueError):c.add('references',value)
    assert len(c.references)==1

def test_failed_save_does_not_replace_existing_file(tmp_path):
    path=tmp_path/'calibration.conf';path.write_text('preserve me')
    with pytest.raises(ValueError):save(path,Config(ppm=float('nan')))
    assert path.read_text()=='preserve me'

def test_example_loads_without_receiver():
    c=load(Path(__file__).parents[1]/'examples/calibration.conf')
    assert len(c.references)>=2 and c.carriers
    c.validate(running=True)
