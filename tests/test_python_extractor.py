from graphguard.extractors.python import extract_python


def test_fastapi_route_and_local_call():
    source = """from fastapi import FastAPI
app = FastAPI()
def price(amount):
    return amount
@app.post('/quote')
def quote(request):
    return price(request.amount)
"""
    result = extract_python(source)
    assert any(
        node.kind == "route" and node.attributes == {"method": "POST", "path": "/quote"}
        for node in result.nodes
    )
    assert any(
        edge.kind == "calls"
        and edge.source_key == "function:quote"
        and edge.target_key == "function:price"
        for edge in result.edges
    )


def test_unknown_call_not_guessed_by_name():
    result = extract_python("def process(client):\n    return client.price()\n")
    assert not any(edge.kind == "calls" for edge in result.edges)


def test_literal_router_and_include_prefixes_are_composed():
    source = """from fastapi import FastAPI, APIRouter
app = FastAPI()
router = APIRouter(prefix='/orders')
@router.get('/{order_id}')
def one(order_id: str):
    return order_id
app.include_router(router, prefix='/v1')
"""
    result = extract_python(source)
    assert any(node.kind == "route" and node.attributes["method"] == "GET" and
               node.attributes["path"] == "/v1/orders/{order_id}" and
               node.attributes["mounted"] for node in result.nodes)


def test_imported_router_mount_is_captured_without_guessing_route():
    app = extract_python("from .orders import router as orders\napp = FastAPI()\n"
                         "app.include_router(orders, prefix='/v2')\n")
    assert len(app.imported_router_mounts) == 1
    assert app.imported_router_mounts[0].alias == "orders"
    assert app.imported_router_mounts[0].prefix == "/v2"
    router = extract_python("router = APIRouter(prefix='/orders')\n"
                            "@router.get('/{id}')\ndef get_order(id): return id\n")
    assert any(node.kind == "route" and node.attributes["mounted"] is False
               for node in router.nodes)


def test_dynamic_router_prefix_is_unresolved():
    source = """from fastapi import APIRouter
router = APIRouter(prefix=runtime_prefix)
@router.get('/orders')
def orders():
    return []
"""
    result = extract_python(source)
    assert not any(node.kind == "route" for node in result.nodes)
    assert any(item.reason == "dynamic_or_unsupported_decorator" for item in result.unknowns)
