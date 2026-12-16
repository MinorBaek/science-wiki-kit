---
type: lint-report
---
# Fixture lint report

A report written with task checkboxes, outside the note folders (Check 34 walks the whole wiki).

- [ ] Unchecked finding: counted
> - [ ] Unchecked finding inside a callout: counted
1. [ ] Unchecked numbered finding: counted
- [x] Ticked finding: not counted (guard)
- Plain bullet: not counted (guard)
- [ ]no space after the box: not a task, not counted (guard)

```markdown
- [ ] Inside a fence: not counted (guard)
```
