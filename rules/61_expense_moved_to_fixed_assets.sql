-- note: cost accounts are found by how they are used (debited by supplier invoices, expense claims or accruals), not by their names. Capitalising at the time of purchase through the payables process is the normal route and is not touched here (rule 60 looks at that route).
-- criterion: A manual journal moves an amount out of a cost account into a fixed asset account, with no supplier invoice and no cash in the entry: spending that was booked as an expense becomes an asset afterwards. The company's own reclassification journals are the base rate: how many of them end in fixed assets, and how this amount stands against the typical reclassification (median and MAD).
-- exoneration: The entry is cited in one of the company's own records (for example an investment request or a board paper), or a later journal that names this entry takes the amount out of fixed assets again (caught and reversed: an error, not a scheme).
-- kind: profit_overstated
-- needs: account:fixed_assets, role:journal, table:expense_accounts
-- expect: the capitalisation memo or investment request behind the journal: who asked for it, who approved it and what the spending really was
-- standard: ISA 240 (improper capitalisation of expenses), ISA 540
with codes as (select groupArray(account_code) as cost_codes from expense_accounts),
     j as (select e.entry_number as entry_number, e.memo as memo, e.amt as amt, e.d as d, e.prep_id as prep_id, e.prep as prep, e.appr as appr,
                  e.dr as dr, e.cr as cr,
                  toUInt8(hasAny(e.cr, (select cost_codes from codes))) as from_cost,
                  toUInt8(hasAny(e.dr, (select cost_codes from codes))) as to_cost,
                  toUInt8(has(e.dr_roles, 'fixed_assets')) as to_asset
           from entries e
           where e.role = 'journal' and not has(e.cr_roles, 'accrued') and not has(e.dr_roles, 'accrued')),
     reclass as (select * from j where from_cost = 1 and (to_cost = 1 or to_asset = 1)),
     med as (select toFloat64(quantileExact(0.5)(amt)) as m from reclass where to_asset = 0),
     base as (select count() as n, countIf(to_asset = 1) as k,
                     toFloat64(quantileExactIf(0.5)(abs(toFloat64(amt) - (select m from med)), to_asset = 0)) as mad
              from reclass),
     names as (select account_code, any(name) as name from expense_accounts group by account_code),
     cited as (select r.entry_number as entry_number, any(t.file) as file
               from (select entry_number from reclass where to_asset = 1) r
               join free_text t on position(t.text, r.entry_number) > 0 group by r.entry_number),
     undone as (select r.entry_number as entry_number, any(u.entry_number) as by_entry
                from (select entry_number from reclass where to_asset = 1) r
                join (select entry_number, memo from entries where role = 'journal' and has(cr_roles, 'fixed_assets')) u
                  on position(u.memo, r.entry_number) > 0
                group by r.entry_number)
select r.entry_number as entry_number, r.prep_id as user_id, r.amt as amount,
       concat('journals from ', arrayStringConcat(arrayMap(code -> transform(code, (select groupArray(account_code) from names), (select groupArray(name) from names), code),
                                                            arrayFilter(code -> has((select cost_codes from codes), code), r.cr)), ' and '), ' into fixed assets') as subject,
       'process' as subject_type,
       concat(r.memo, ' | ', toString(r.d), ': ', toString(r.amt), ' moved from ', arrayStringConcat(r.cr, '+'), ' to ', arrayStringConcat(r.dr, '+'),
              ' by journal, prepared by ', r.prep, if(r.appr != '', concat(', approved by ', r.appr), ''), '; ',
              toString((select k from base)), ' of the company''s ', toString((select n from base)),
              ' reclassification journals out of cost accounts end in fixed assets; the typical reclassification between cost accounts is ',
              ifNull(toString(round((select m from med), 2)), 'not measurable: there is none'), ' (MAD ',
              ifNull(toString(round((select mad from base), 2)), 'none'), ')') as detail,
       toUInt8(c.file != '' or u.by_entry != '') as exonerated,
       multiIf(c.file != '', concat('the entry is cited in ', c.file),
               u.by_entry != '', concat('reversed by the later journal ', u.by_entry, ', which names this entry and takes the amount out of fixed assets again'),
               'no company record cites this entry and no later journal reverses it') as exoneration
from reclass r left join cited c on c.entry_number = r.entry_number left join undone u on u.entry_number = r.entry_number
where r.to_asset = 1
