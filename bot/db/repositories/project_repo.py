from datetime import datetime, timezone

from sqlalchemy import select, update, func
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models.project import Project, ProjectTeam, ProjectType, TeamRole
from bot.utils.constants import MAX_PROJECTS_PER_USER


class ProjectRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, project_id: int) -> Project | None:
        result = await self.session.execute(
            select(Project).where(Project.project_id == project_id)
        )
        return result.scalar_one_or_none()

    async def get_by_username(self, username: str) -> Project | None:
        result = await self.session.execute(
            select(Project).where(Project.username == username.lower())
        )
        return result.scalar_one_or_none()

    async def list_by_owner(self, owner_id: int) -> list[Project]:
        result = await self.session.execute(
            select(Project)
            .where(Project.owner_id == owner_id, Project.is_active == True)
            .order_by(Project.created_at.desc())
        )
        return list(result.scalars().all())

    async def list_by_user(self, user_id: int) -> list[Project]:
        """Проекты, где user — владелец или член команды."""
        owned = await self.list_by_owner(user_id)

        team_result = await self.session.execute(
            select(ProjectTeam.project_id).where(ProjectTeam.user_id == user_id)
        )
        team_project_ids = [r[0] for r in team_result.all()]

        if team_project_ids:
            team_projects_result = await self.session.execute(
                select(Project)
                .where(
                    Project.project_id.in_(team_project_ids),
                    Project.is_active == True,
                )
            )
            team_projects = list(team_projects_result.scalars().all())
        else:
            team_projects = []

        seen_ids = {p.project_id for p in owned}
        combined = list(owned)
        for p in team_projects:
            if p.project_id not in seen_ids:
                combined.append(p)
        return combined

    async def count_by_owner(self, owner_id: int) -> int:
        result = await self.session.execute(
            select(func.count())
            .select_from(Project)
            .where(Project.owner_id == owner_id, Project.is_active == True)
        )
        return result.scalar_one()

    async def can_create(self, owner_id: int) -> bool:
        count = await self.count_by_owner(owner_id)
        return count < MAX_PROJECTS_PER_USER

    async def create(
        self,
        owner_id: int,
        registrar_id: int,
        title: str,
        username: str,
        project_type: ProjectType,
        description: str = "",
        subscribers_count: int = 0,
        cover_photo_url: str | None = None,
    ) -> Project:
        project = Project(
            owner_id=owner_id,
            registrar_id=registrar_id,
            title=title,
            username=username.lower(),
            type=project_type,
            description=description,
            subscribers_count=subscribers_count,
            cover_photo_url=cover_photo_url,
            stats_updated_at=datetime.now(timezone.utc),
        )
        self.session.add(project)
        await self.session.flush()
        return project

    async def update_field(self, project_id: int, **kwargs) -> None:
        await self.session.execute(
            update(Project).where(Project.project_id == project_id).values(**kwargs)
        )

    async def deactivate(self, project_id: int) -> None:
        await self.update_field(project_id, is_active=False)

    async def verify(self, project_id: int) -> None:
        await self.update_field(project_id, is_verified=True)

    async def set_boost(self, project_id: int, until: datetime) -> None:
        await self.update_field(project_id, is_boosted=True, boost_until=until)

    async def update_stats(self, project_id: int, subscribers_count: int) -> None:
        await self.update_field(
            project_id,
            subscribers_count=subscribers_count,
            stats_updated_at=datetime.now(timezone.utc),
        )

    async def add_team_member(
        self, project_id: int, user_id: int, role: TeamRole
    ) -> ProjectTeam:
        member = ProjectTeam(
            project_id=project_id,
            user_id=user_id,
            role=role,
        )
        self.session.add(member)
        await self.session.flush()
        return member

    async def remove_team_member(self, project_id: int, user_id: int) -> None:
        result = await self.session.execute(
            select(ProjectTeam).where(
                ProjectTeam.project_id == project_id,
                ProjectTeam.user_id == user_id,
            )
        )
        member = result.scalar_one_or_none()
        if member:
            await self.session.delete(member)

    async def get_team(self, project_id: int) -> list[ProjectTeam]:
        result = await self.session.execute(
            select(ProjectTeam).where(ProjectTeam.project_id == project_id)
        )
        return list(result.scalars().all())

    async def is_owner_or_manager(self, project_id: int, user_id: int) -> bool:
        project = await self.get(project_id)
        if project and project.owner_id == user_id:
            return True
        result = await self.session.execute(
            select(ProjectTeam).where(
                ProjectTeam.project_id == project_id,
                ProjectTeam.user_id == user_id,
                ProjectTeam.role == TeamRole.MANAGER,
            )
        )
        return result.scalar_one_or_none() is not None
