-- v3: a project owns its research method. default_taxonomy = taxonomies.name used by classification tools and stats;
-- method_md = free-form description of how this project is researched. Both nullable and additive (old code ignores them).
ALTER TABLE projects ADD COLUMN default_taxonomy TEXT;
ALTER TABLE projects ADD COLUMN method_md TEXT;
-- projects that existed before v3 were all pain-point projects
UPDATE projects SET default_taxonomy = 'pain_point' WHERE default_taxonomy IS NULL;
