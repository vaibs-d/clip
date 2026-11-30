# `examples` - agent projects

Agent projects that run on RWAP. Each is a normal project (`rya.agent.yaml` +
`src/agent.py`) you can `cd` into and `rya dev`.

## Projects

- `loan-renewal/` - CLIP, the RAKBANK SME loan-renewal agent: document reading,
  the LA workbook, the web page and their tests.

## Notes

- Build the image with `deploy/aws/Dockerfile.project`
  (`--build-arg PROJECT=examples/loan-renewal`).
