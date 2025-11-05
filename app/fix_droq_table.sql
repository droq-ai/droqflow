-- Fix droq_deployment table schema
-- Drop table if it exists with wrong schema
DROP TABLE IF EXISTS droq_deployment CASCADE;

-- Create enum type
DO $$ BEGIN
    CREATE TYPE deployment_status_enum AS ENUM ('CREATED', 'BUILDING', 'DEPLOYING', 'RUNNING', 'STOPPED', 'ERROR');
EXCEPTION WHEN duplicate_object THEN null;
END $$;

-- Table will be created by migration
