-- Erasure: what stays behind in the server's own files, and what verify needs to check it.
-- docs/contracts/api/audit-service.md, sections 5.6 and 8; README.md of this service,
-- "Erasure and the files of PostgreSQL".

-- Setting the key columns to NULL leaves the old row version in the table file. After an
-- erasure audit-service rewrites the key table (VACUUM FULL), as audit_writer. MAINTAIN is
-- the right to do that; it gives no right to read, change or delete a row.
GRANT MAINTAIN ON aud.subject_key TO audit_writer;

-- verify asks, for every destroyed key, for the erasure.done event that records it.
CREATE INDEX event_erasure_subject ON aud.event ((fields ->> 'subject_id')) WHERE event_type = 'erasure.done';
