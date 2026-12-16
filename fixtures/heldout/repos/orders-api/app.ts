import express from "express";
import {router as orders} from "./routes";

const app = express();
app.use("/api", orders);
