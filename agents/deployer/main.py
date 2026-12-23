"""Agent 5. Publishes a validated project to Vercel, and optionally to GitHub."""
from agents.deployer.github_client import GitHubClient
from agents.deployer.vercel_client import VercelClient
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

        github_url = None
        if self.github:
            try:
                github_url = await self.github.push(name, files)
            except Exception as exc:  # the site can still go live
                self.log.warning("[%s] GitHub push failed: %s", event.pipeline_id, exc)

        url = await self.vercel.deploy(name, files) if self.vercel else None
        result = DeployEvent(pipeline_id=event.pipeline_id, success=True, url=url, github_url=github_url, skipped=url is None)
        store.write_json("deploy.json", result)
        return result


if __name__ == "__main__":
    main(Deployer)
