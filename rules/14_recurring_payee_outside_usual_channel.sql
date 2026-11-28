-- criterion: A payee outside the supplier list is paid again and again, every time prepared by the same person, and that person prepares hardly any other such payee, while most recurring payees of this kind are prepared by one other person (the usual channel for them).
-- exoneration: The payee is named in one of the company's own records (lease, loan, insurance, tax, board paper) or in the register of disclosed interests.
-- kind: cash_out
-- needs: role:cash_out, anyparty:cash_out, record:suppliers
-- uses: record:staff, record:disclosures
-- expect: the voucher (who recorded the approval, in whose name and by which route) and the payee setup (address as keyed against the registered address, who entered the account, whose account it is)
-- standard: ISA 240 (fictitious vendors and override of controls), ISA 500
with payees as (
    select e.* from entries e
    where e.role = 'cash_out' and e.party != ''
      and e.party not in (select name from std_suppliers)
      and e.party not in (select name from std_staff)
),
known as (
    select p.party as party
    from (select distinct party from payees) p
    join free_text t on positionCaseInsensitive(t.text, p.party) > 0
    group by p.party
),
disclosed as (
    select p.party as party
    from (select distinct party from payees where length(party) >= 5) p
    join std_disclosures d on positionCaseInsensitive(concat(d.supplier, ' ', d.nature), p.party) > 0
    group by p.party
),
-- recurring payees that no company record explains and that one person alone prepares
per as (
    select y.party as party, count() as n, sum(y.amt) as total, any(y.prep_id) as sole_id, any(y.prep) as sole_name, uniqExact(y.prep_id) as preparers
    from payees y
    where y.party not in (select party from known) and y.party not in (select party from disclosed) and y.prep_id != ''
    group by y.party
    having n >= {payee_recurring_min:UInt32} and preparers = 1
),
chan as (select sole_id, any(sole_name) as sole_name, count() as k from per group by sole_id),
usual as (select argMax(sole_name, k) as usual_name, max(k) as usual_k from chan)
select p.entry_number as entry_number, p.prep_id as user_id, p.amt as amount,
       p.party as subject, 'payee' as subject_type,
       concat(p.memo, ' | one of ', toString(per.n), ' payments to this payee (', toString(round(per.total, 2)), ' in total), all prepared by ', per.sole_name,
              ', who prepares ', toString(c.k), ' recurring payee(s) of this kind; ', (select usual_name from usual), ' prepares ', toString((select usual_k from usual)),
              ' | approved by ', p.appr) as detail,
       toUInt8(0) as exonerated, 'payee appears in no company record' as exoneration
from payees p join per on per.party = p.party join chan c on c.sole_id = per.sole_id
where c.k <= {payee_channel_max:UInt32}
  and (select usual_k from usual) >= {payee_channel_min_usual:UInt32}
  and c.k * {payee_channel_factor:UInt32} <= (select usual_k from usual)
