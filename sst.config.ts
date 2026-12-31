/// <reference path="./.sst/platform/config.d.ts" />

export default $config({
  app(input) {
    return {
      name: "zaen-desk-platform",
      home: "aws",
      removal: input?.stage === "production" ? "retain" : "remove",
      providers: {
        aws: {
          region: "us-east-1",
        },
      },
    };
  },
  async run() {
    const sessionSecret = new sst.Secret("SessionSecret");
    const whopApiKey = new sst.Secret("WhopApiKey", "");
    const whopProductId = new sst.Secret("WhopProductId", "");
    const openaiApiKey = new sst.Secret("OpenaiApiKey", "");
    const anthropicApiKey = new sst.Secret("AnthropicApiKey", "");

    // No NAT: Fargate tasks sit in public subnets with public IPs and reach
    // Kalshi / Polymarket directly. RDS stays in private subnets.
    const vpc = new sst.aws.Vpc("Vpc", { az: 2 });

    // db.t4g.micro is the smallest sensible always-on Postgres. Aurora
    // Serverless v2 cannot go below 0.5 ACU, which costs more than this
    // instance for a staging desk that is up all month.
    const database = new sst.aws.Postgres("Database", {
      vpc,
      instance: "t4g.micro",
      version: "16",
      storage: "20 GB",
      database: "zaen",
      username: "zaen",
    });

    const envelopeKey = new aws.kms.Key("EnvelopeKey", {
      description: "Zaen Desk envelope-encryption master key",
      enableKeyRotation: true,
    });
    new aws.kms.Alias("EnvelopeKeyAlias", {
      name: `alias/zaen-desk-${$app.stage}`,
      targetKeyId: envelopeKey.keyId,
    });

    const databaseUrl = $resolve([
      database.username,
      database.password,
      database.host,
      database.port,
      database.database,
    ]).apply(
      ([user, password, host, port, name]) =>
        `postgresql+asyncpg://${encodeURIComponent(user)}:${encodeURIComponent(password)}@${host}:${port}/${name}`,
    );

    const cluster = new sst.aws.Cluster("Cluster", { vpc });

    const sharedEnv = {
      DATABASE_URL: databaseUrl,
      SESSION_SECRET: sessionSecret.value,
      KMS_KEY_ID: envelopeKey.keyId,
      LIVE_TRADING_ENABLED: "false",
      WHOP_API_KEY: whopApiKey.value,
      WHOP_PRODUCT_ID: whopProductId.value,
      OPENAI_API_KEY: openaiApiKey.value,
      ANTHROPIC_API_KEY: anthropicApiKey.value,
      KALSHI_ENV: "production",
    };

    const kmsPermissions = [
      {
        actions: ["kms:Encrypt", "kms:Decrypt", "kms:DescribeKey"],
        resources: [envelopeKey.arn],
      },
    ];

    const api = new sst.aws.Service("Api", {
      cluster,
      cpu: "0.25 vCPU",
      memory: "0.5 GB",
      scaling: { min: 1, max: 1 },
      image: {
        context: "./backend",
        dockerfile: "Dockerfile",
      },
      environment: {
        ...sharedEnv,
        // Staging dashboard is on CloudFront; the browser sends a bearer
        // token, not cookies, so a wildcard origin is enough here.
        CORS_ORIGINS: "*",
      },
      permissions: kmsPermissions,
      loadBalancer: {
        ports: [{ listen: "80/http", forward: "8000/http" }],
        health: {
          "8000/http": {
            path: "/v1/health",
            successCodes: "200",
          },
        },
      },
      logging: { retention: "1 week" },
    });

    new sst.aws.Service("Worker", {
      cluster,
      cpu: "0.25 vCPU",
      memory: "0.5 GB",
      scaling: { min: 1, max: 1 },
      image: {
        context: "./backend",
        dockerfile: "Dockerfile",
      },
      command: ["python", "-m", "zaen_desk.worker"],
      environment: sharedEnv,
      permissions: kmsPermissions,
      logging: { retention: "1 week" },
    });

    const dashboard = new sst.aws.StaticSite("Dashboard", {
      path: "frontend",
      build: {
        command: "npm run build",
        output: "dist",
      },
      environment: {
        VITE_API_URL: api.url,
      },
      errorPage: "index.html",
    });

    return {
      api: api.url,
      dashboard: dashboard.url,
      database: database.host,
      kmsKeyId: envelopeKey.keyId,
    };
  },
});
