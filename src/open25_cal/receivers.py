"""Device selection for the two concrete native APIs; no radio control layer."""
from . import airspy, rtlsdr

def devices():
    found, errors = [], []
    try:
        found += [{'kind': 'airspy', 'serial': s, 'label': f'Airspy · {s}'} for s in airspy.devices()]
    except (OSError, RuntimeError) as e: errors.append('Airspy: ' + str(e))
    try:
        for index, identity in rtlsdr.devices():
            brand = 'RTL-SDR Blog' if 'blog' in ' '.join(identity[:2]).lower() else 'RTL-SDR'
            found.append({'kind': 'rtl', 'index': index, 'identity': identity,
                          'label': f'{brand} · {identity[1]} · {identity[2]} · #{index}'})
    except (OSError, RuntimeError) as e: errors.append('RTL-SDR: ' + str(e))
    return found, errors

def open_receiver(selected, config):
    if selected['kind'] == 'airspy':
        if config.gain != int(config.gain): raise ValueError('Airspy gain must be 0–21, whole numbers')
        return airspy.Airspy(selected['serial'], sample_rate=config.sample_rate, gain=int(config.gain))
    return rtlsdr.RTLSDR(selected['index'], selected['identity'], sample_rate=config.sample_rate, gain=config.gain)

def sample_rates(selected, current=None):
    if selected['kind']=='airspy':return airspy.sample_rates(selected['serial'])
    rates=[1024000,1536000,2048000,2400000]
    if rtlsdr.supports_sample_rate(current):rates.append(current)
    return sorted(set(rates))
