#!/bin/bash
# Initialize the database and seed default data

set -e

echo "Waiting for PostgreSQL..."
until pg_isready -h "${POSTGRES_HOST:-localhost}" -p "${POSTGRES_PORT:-5432}" -U "${POSTGRES_USER:-testpilot}"; do
  sleep 2
done

echo "Running Alembic migrations..."
cd /app
alembic upgrade head

echo "Seeding default organization and admin user..."
python -c "
from app.core.database import SessionLocal, engine
from app.core.security import get_password_hash
from app.models.user import Organization, User
from app.models.config import AIProviderConfig
from app.core.security import encrypt_value
import os

db = SessionLocal()
try:
    org = db.query(Organization).filter(Organization.slug == 'default').first()
    if not org:
        org = Organization(name='Default Organization', slug='default', description='Default organization')
        db.add(org)
        db.commit()
        db.refresh(org)

    admin = db.query(User).filter(User.username == 'admin').first()
    if not admin:
        admin = User(
            email='admin@testpilot.ai',
            username='admin',
            hashed_password=get_password_hash('admin123'),
            full_name='Administrator',
            role='admin',
            is_superuser=True,
            organization_id=org.id,
        )
        db.add(admin)
        db.commit()

    qa = db.query(User).filter(User.username == 'qa_engineer').first()
    if not qa:
        qa = User(
            email='qa@testpilot.ai',
            username='qa_engineer',
            hashed_password=get_password_hash('qa123'),
            full_name='QA Engineer',
            role='qa_engineer',
            organization_id=org.id,
        )
        db.add(qa)
        db.commit()

    # Default NVIDIA provider if API key present
    if os.getenv('NVIDIA_API_KEY'):
        prov = db.query(AIProviderConfig).filter(AIProviderConfig.provider_type == 'nvidia').first()
        if not prov:
            prov = AIProviderConfig(
                name='NVIDIA NIM',
                provider_type='nvidia',
                api_base_url='https://integrate.api.nvidia.com/v1',
                model_name=os.getenv('AI_MODEL', 'meta/llama-3.1-405b-instruct'),
                vision_model_name=os.getenv('AI_VISION_MODEL', 'nvidia/nemotron-vision-7b'),
                api_key_encrypted=encrypt_value(os.getenv('NVIDIA_API_KEY')),
                max_tokens=4096,
                temperature=0.2,
                is_enabled=True,
                supports_structured_output=True,
                supports_tool_calling=True,
                supports_vision=True,
                priority=1,
            )
            db.add(prov)
            db.commit()
    db.commit()
finally:
    db.close()
"

echo "Initialization complete."
