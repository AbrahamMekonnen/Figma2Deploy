"""Agent 5. Publishes a validated project.

With GitHub set up: push to a new repository, and let Vercel deploy from there.
Without: upload the files to Vercel directly.
"""
from agents.deployer.github_client import GitHubClient, Repository
from agents.deployer.vercel_client import VercelClient, VercelError
from agents.design_interpreter.figma_parser import slug
from shared.agent import Agent, main
from shared.schemas import ArchitecturePlan, DeployEvent, Topic, ValidationResult
from shared.storage import PipelineStore


class Deployer(Agent):
    name = "deployer"
    consumes = Topic.VALIDATION_RESULT
    produces = Topic.DEPLOY_EVENTS
    event_type = ValidationResult

    def __init__(self, settings, vercel: VercelClient | None = None, github: GitHubClient | None = None):
        super().__init__(settings)
        self.vercel = vercel or (VercelClient(settings.vercel_token) if settings.vercel_token else None)
        self.github = github or (
            GitHubClient(settings.github_token, settings.github_owner)
            if settings.github_token and settings.github_owner else None
        )

    async def handle(self, event: ValidationResult, store: PipelineStore) -> DeployEvent | None:
        if not event.success:
            return None  # the API has already reported the failure
        if store.exists("deploy.json"):  # redelivered message: do not deploy twice
            return store.read_model("deploy.json", DeployEvent)

        plan = store.read_model("architecture_plan.json", ArchitecturePlan)
        name = f"{slug(plan.title)[:40].strip('-') or 'site'}-{event.pipeline_id[:6]}"
        files = {path: store.project_path(path).read_bytes() for path in store.project_files()}

        repository = None
        if self.github:
            try:
                repository = await self.github.push(name, files)
            except Exception as exc:  # the site can still go live
                self.log.warning("[%s] GitHub push failed: %s", event.pipeline_id, exc)

        url = await self._publish(name, files, repository) if self.vercel else None
        result = DeployEvent(
            pipeline_id=event.pipeline_id, success=True, url=url, github_url=repository.url if repository else None, skipped=url is None
        )
        store.write_json("deploy.json", result)
        return result

    async def _publish(self, name: str, files: dict[str, bytes], repository: Repository | None) -> str:
        if repository:
            try:
                return await self.vercel.deploy_from_github(name, repository.id, repository.branch)
            except VercelError as exc:  # usually: Vercel has no access to the new repository
                self.log.warning("could not deploy from GitHub, uploading the files instead: %s", exc)
        return await self.vercel.deploy(name, files)


if __name__ == "__main__":
    main(Deployer)
