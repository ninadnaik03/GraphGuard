import express from "express";
const app = express();
const router = express.Router();
app.use(runtimePrefix, router);
router.post("/orders/:id", (_req, res) => res.json({ok: true}));
