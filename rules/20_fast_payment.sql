-- criterion: A supplier invoice was paid within a few days while this company usually pays after weeks.
-- exoneration: The supplier is always paid that fast (its own median is also short).
-- standard: ISA 240 (related-party and fictitious-vendor indicators)
with inv as (select party, inv_ref, min(d) as inv_d, any(entry_number) as inv_entry, any(appr_id) as appr_id, any(prep_id) as prep_id, sum(amt) as amt
             from entries where src = 'Accounts Payable' and has(cr, 'AP 001') group by party, inv_ref),
     pay as (select party, inv_ref, min(d) as pay_d, any(entry_number) as pay_entry from entries where src = 'Cash Disbursements' group by party, inv_ref),
     j as (select i.*, p.pay_d, p.pay_entry, dateDiff('day', i.inv_d, p.pay_d) as days from inv i join pay p on p.party = i.party and p.inv_ref = i.inv_ref),
     overall as (select quantileExact(0.5)(days) as med from j),
     per as (select party, quantileExact(0.5)(days) as med_party, count() as n from j group by party)
select j.pay_entry as entry_number, if(j.appr_id != '', j.appr_id, j.prep_id) as user_id, j.amt as amount,
       concat(j.party, ' inv ', j.inv_ref, ' (', j.inv_entry, ') paid after ', toString(j.days), ' days; company median ', toString((select med from overall)), ', supplier median ', toString(per.med_party)) as detail,
       toUInt8(per.med_party <= (select med from overall) / 2 and per.n >= 10) as exonerated,
       if(exonerated = 1, 'this supplier is regularly paid fast', 'faster than both the company and the supplier norm') as exoneration
from j join per on per.party = j.party
where j.days <= (select med from overall) / 3
