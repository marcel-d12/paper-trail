-- note: works with few events, where the bunching test of rule 22 has no power. The test assumes that a supplier's invoices are spread evenly over the ledger period; suppliers that order in bursts make it optimistic, hence the strict cut-off and the correction for the number of limits tried. The ledger does not name the requester: the purchase orders do.
-- criterion: Several invoices of one supplier fall within a few days, each at or under an approval limit of the authority matrix and together above it. For this supplier's own invoices in that band, the expected number of such clusters under evenly spread dates (number of k-subsets times the probability that k dates fall within the window, times the number of limits tried) is far below one.
-- exoneration: none in the free data (a framework agreement with call-offs looks the same in the ledger; the purchase orders and the contract file decide).
-- kind: control_breach
-- needs: role:supplier_invoice, party:supplier_invoice, record:authority
-- expect: the purchase orders behind these invoices: whether one requirement was split, who requested each part and who approved each part alone
-- standard: ISA 240 (circumvention of authorisation limits), ISA 315
with lims as (select distinct toFloat64(approval_limit) as lim from person_limits where approval_limit > 0 and approval_limit < 1e17
              union distinct
              select distinct if(lower(approval_limit) = 'unlimited', 0, ifNull(toFloat64OrNull(replaceAll(approval_limit, ',', '')), 0)) as lim
              from std_authority where lim > 0),
     nl as (select count() as n from lims),
     span as (select toFloat64(days) as days from ledger_span),
     inv as (select e.entry_number as entry_number, e.party as party, e.amt as amt, assumeNotNull(e.d) as d, e.appr_id as appr_id, e.appr as appr, e.prep_id as prep_id
             from entries e where e.role = 'supplier_invoice' and e.party != '' and e.d is not null),
     band as (select i.entry_number as entry_number, i.party as party, i.amt as amt, i.d as d, i.appr_id as appr_id, i.appr as appr, i.prep_id as prep_id, l.lim as lim
              from inv i cross join lims l where i.amt >= {split_cluster_floor:Float64} * l.lim and i.amt <= l.lim),
     per as (select party, lim, toFloat64(count()) as m from band group by party, lim),
     win as (select a.party as party, a.lim as lim, a.d as d0, toFloat64(count()) as k, sum(b.amt) as win_total,
                    arraySort(groupArray(b.entry_number)) as ids
             from band a join band b on b.party = a.party and b.lim = a.lim
             where b.d >= a.d and b.d <= a.d + {split_cluster_days:UInt32}
             group by a.party, a.lim, a.entry_number, a.d),
     best as (select party, lim, max(k) as kmax, argMax(ids, (k, win_total)) as best_ids, argMax(win_total, (k, win_total)) as best_total,
                     argMax(d0, (k, win_total)) as best_d0
              from win where win_total > lim group by party, lim),
     scored as (select b.party as party, b.lim as lim, p.m as m, b.kmax as k, b.best_ids as ids, b.best_total as total, b.best_d0 as d0,
                       (select n from nl) * exp(lgamma(p.m + 1) - lgamma(b.kmax + 1) - lgamma(p.m - b.kmax + 1))
                           * (b.kmax * pow(least({split_cluster_days:UInt32} / (select days from span), 1), b.kmax - 1)
                              - (b.kmax - 1) * pow(least({split_cluster_days:UInt32} / (select days from span), 1), b.kmax)) as expected
                from best b join per p on p.party = b.party and p.lim = b.lim
                where b.kmax >= {split_cluster_min:UInt32}),
     pick as (select sc.party as party, argMin(sc.lim, sc.expected) as lim, argMin(sc.m, sc.expected) as m, argMin(sc.k, sc.expected) as k,
                     argMin(sc.ids, sc.expected) as ids, argMin(sc.total, sc.expected) as total, argMin(sc.d0, sc.expected) as d0,
                     min(sc.expected) as least_expected
              from scored sc group by sc.party having 1 - exp(-min(sc.expected)) < {split_cluster_tail:Float64})
select x.entry_number as entry_number, if(x.appr_id != '', x.appr_id, x.prep_id) as user_id, x.amt as amount,
       x.party as subject, 'supplier' as subject_type,
       concat(x.party, ' invoice of ', toString(x.amt), ' on ', toString(x.d), ': one of ', toString(toUInt32(p.k)), ' invoices within ',
              toString({split_cluster_days:UInt32}), ' days from ', toString(p.d0), ', each at or under the approval limit ', toString(p.lim),
              ', together ', toString(round(p.total, 2)), '; this supplier has ', toString(toUInt32(p.m)),
              ' invoices in that band over the whole period, so about ', toString(round(p.least_expected, 5)),
              ' such clusters would be expected by chance', if(x.appr != '', concat('; approved by ', x.appr), '; the ledger names no approver')) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from pick p array join p.ids as cluster_entry
join band x on x.entry_number = cluster_entry and x.party = p.party and x.lim = p.lim
