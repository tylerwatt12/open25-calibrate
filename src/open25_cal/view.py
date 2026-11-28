"""Compact measurements and one source of meanings for symbols and tooltips."""
from .model import TX_LIMIT_HZ
COLUMNS=('MHz','Last','Average','Sync BER','Use')
GREEN=0x087B12
ORANGE=0x0080D8
GRAY=0x808080
TEXT=0x202020
TRACE_COLORS=(0xC56B00,0x397C12,0x0082D3,0xA3498E,0x9B9C00,0x5757C9)

def trace_color(index):
    return TRACE_COLORS[index%len(TRACE_COLORS)]

def row_status(row,reference,elapsed,ready):
    if not row.get('accepted'):
        age=max(0,int(elapsed-row.get('elapsed_seconds',elapsed)))
        held='raw_hz' in row
        symbol='—'+(f' {age} s' if held and age>=2 else '')
        tip=f'No valid reading in the latest capture. Last valid reading {age} s ago.' if held else 'No valid reading yet.'
        return symbol,GRAY,tip
    if reference:
        used=row.get('used_for_correction')
        if used is None:return '◷',ORANGE,'Reference use is being checked.'
        return ('✓',GREEN,'Used for SDR correction.') if used else ('◇',ORANGE,'Excluded from SDR correction.')
    error=row.get('current_offset_hz',0)
    if abs(error)<=TX_LIMIT_HZ:
        return ('✓',GREEN,'Within ±100 Hz.') if ready else ('○',GRAY,'SDR settling; range not yet confirmed.')
    direction='Lower' if error>0 else 'Raise'
    return ('↓' if error>0 else '↑',ORANGE if ready else GRAY,
            ('' if ready else 'SDR settling; ')+f'{direction} TX offset by {abs(error):.0f} Hz.')

def cells(row,reference,elapsed,ready,unit=None):
    unit=unit or ('PPM' if reference else 'Hz')
    suffix='ppm' if unit=='PPM' else 'offset_hz'
    def number(kind):
        value=row.get(kind+'_'+suffix)
        return '—' if value is None else f'{value:+.{4 if unit=="PPM" else 1}f}'
    ber=row.get('average_sync_ber')
    return [f'{row["known_hz"]/1e6:.6f}',number('current'),number('average'),
            '—' if ber is None else f'{ber:.2%}',row_status(row,reference,elapsed,ready)[0]]
