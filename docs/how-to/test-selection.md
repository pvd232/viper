# Select tests from declaration relationships

`viper.test_impact.select_tests()` accepts relationships supplied by a source
analyzer or by the application. It selects observing tests and reports changed
declarations whose observers remain unknown. Run the selected tests separately,
and establish graph completeness through analyzer validation.

This complete Python example shows a changed training function, a caller, and
the test that observes that caller:

```python
from viper.test_impact import DeclarationId, TestRef, select_tests

fit = DeclarationId("package/training.py:fit")
pipeline = DeclarationId("package/pipeline.py:run")
test_pipeline = DeclarationId("tests/test_pipeline.py:test_saved_model")
selection = select_tests(
    (fit,),
    dependents={fit: (pipeline,), pipeline: (test_pipeline,)},
    observers={},
    test_refs_by_declaration={
        test_pipeline: TestRef("tests/test_pipeline.py::test_saved_model"),
    },
)
assert selection.tests == ("tests/test_pipeline.py::test_saved_model",)
assert selection.unresolved == ()
print(selection.tests)

unknown = select_tests(
    (DeclarationId("package/native.py:unmapped"),),
    dependents={},
    observers={},
    test_refs_by_declaration={},
)
assert unknown.unresolved == ("package/native.py:unmapped",)
print("Run the owning suite when observers remain unresolved.")
```

The example supplies its graph relationships explicitly. To analyze real Python source, the checkout's
[graph builder](../../tools/build_test_impact_graph.py) invokes CodeQL and binds
the result to the analyzed bytes. The
[pytest adapter](../../tools/select_impacted_tests.py) and
[unittest adapter](../../tools/select_unittest_tests.py) validate that identity,
translate test names, and return a declared fallback when selection is unresolved.
Run these tools from the VIPER checkout with CodeQL installed. Inspect their `--help` for required analyzed roots and
fallbacks. The [testing guide](../development/testing.md) owns contributor gates.
