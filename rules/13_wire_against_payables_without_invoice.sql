-- note: payments to suppliers normally leave through one journal source (the payment run). This rule looks only at the few that do not, and only where the ledger holds no invoice of the payee at all: the debit then sits in accounts payable with nothing to settle.
-- criterion: A payment is booked against accounts payable outside the payment run, to a payee of whom the ledger holds no invoice: money leaves without an expense being shown, and the debit hides among the payables.
-- exoneration: The payee is named in one of the company's own records (for example an opening item, a lease, a loan or an insurance policy).
-- kind: cash_out
-- needs: role:supplier_payment, party:supplier_payment, record:suppliers
-- uses: record:staff
-- expect: the voucher (who recorded the approval and by which route), the payee setup (whose account it is, who entered it) and whatever the payable is said to settle
-- standard: ISA 240 (fictitious vendors and override of controls), ISA 505
with pay as (select * from entries where role = 'supplier_payment' and party != ''),
     invoiced as (select distinct party from entries where role in ('supplier_invoice', 'supplier_credit') and party != ''),
     by_source as (select src, count() as n from pay group by src),
     usual as (select argMax(src, n) as usual_src, max(n) as usual_n, sum(n) as all_n from by_source),
     known as (select p.party as party
               from (select distinct party from pay where src != (select usual_src from usual)) p
               join free_text t on positionCaseInsensitive(t.text, p.party) > 0
               group by p.party)
select p.entry_number as entry_number, p.prep_id as user_id, p.amt as amount,
       p.party as subject, 'payee' as subject_type,
       concat(p.memo, ' | ', toString(p.d), ': booked against accounts payable through ', p.src, ', not through ', (select usual_src from usual),
              ', which carries ', toString((select usual_n from usual)), ' of the ', toString((select all_n from usual)),
              ' payments to suppliers; the ledger holds no invoice of this payee',
              if(p.party in (select name from std_suppliers), '', ' and the supplier list does not name it'),
              ' | prepared by ', p.prep, if(p.appr != '', concat(', approved by ', p.appr), '')) as detail,
       toUInt8(p.party in (select party from known)) as exonerated,
       if(p.party in (select party from known), 'the payee is named in one of the company''s own records', 'the payee appears in no company record') as exoneration
from pay p
where p.src != (select usual_src from usual)
  and (select usual_n from usual) >= 0.9 * (select all_n from usual)
  and p.party not in (select party from invoiced)
