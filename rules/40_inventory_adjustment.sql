-- criterion: Stock was written down outside a sale (count adjustment or write-off).
-- exoneration: none in the free data (needs the count sheets and movement records).
-- kind: cash_out
-- expect: the count sheet, the movement records and who signed the adjustment
-- standard: ISA 501 (inventory), ISA 240 (misappropriation of assets)
select entry_number, if(appr_id != '', appr_id, prep_id) as user_id, amt as amount,
       if(extract(memo, 'SITE-\\d+') != '', extract(memo, 'SITE-\\d+'), 'stock adjustments') as subject, 'site' as subject_type,
       concat(memo, ' | prepared by ', prep, ', approved by ', appr) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from entries where src = 'Inventory' and not has(dr, 'COGS 001') and has(cr, 'INVENTORY 001')
