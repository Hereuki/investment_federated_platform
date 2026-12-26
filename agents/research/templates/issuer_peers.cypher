// Peers of one issuer. Look-up (kind graph), the rewrite of issuer_peers.rq (branch 47).
// The compiler adds the :Build match, the provenance of `link` and the limit; no $deny (look-up).
MATCH (issuer:Issuer {id: $issuer})-[link:PEER_OF]->(peer:Issuer)
WHERE issuer.name IS NOT NULL AND peer.name IS NOT NULL
RETURN issuer.id AS issuer, issuer.name AS issuer_name, peer.id AS peer, peer.name AS peer_name
ORDER BY peer
