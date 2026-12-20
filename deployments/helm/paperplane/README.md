# Plane-CE Helm Chart

## Pre-requisite

- A working Kubernetes cluster
- `kubectl` and `helm` on the client system that you will use to install our Helm charts
- An ingress controller installed in your cluster:
  - **Traefik** — install via Helm: [`traefik/traefik`](https://artifacthub.io/packages/helm/traefik/traefik)
    ```bash
    helm repo add traefik https://traefik.github.io/charts
    helm repo update
    helm upgrade --install traefik traefik/traefik \
      --create-namespace \
      --namespace traefik \
      --wait
    ```
  - **nginx** — install via Helm: [`ingress-nginx/ingress-nginx`](https://artifacthub.io/packages/helm/ingress-nginx/ingress-nginx)
    ```bash
    helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx
    helm repo update
    helm install ingress-nginx ingress-nginx/ingress-nginx --namespace ingress-nginx --create-namespace
    ```

## Installing Plane

1. Open Terminal or any other command-line app that has access to Kubernetes tools on your local system.
1. The chart is published as an OCI artifact to GitHub Container Registry, so no `helm repo add` is needed. Reference it directly as `oci://ghcr.io/inomotech-foss/charts/paperplane` and pin the version with `--version`.

   If the packages are private, log in first:

   ```bash
   helm registry login ghcr.io -u <github-username>
   ```

1. Set-up and customization

   - Quick set-up

     This is the fastest way to deploy Plane with default settings. This will create stateful deployments for Postgres, Rabbitmq, Redis, and Minio with a persistent volume claim using the default storage class. This also sets up the ingress routes for you using `nginx` ingress class.

     > To customize this, see `Custom ingress routes` below.

     Continue to be on the same Terminal window as you have so far, copy the code below, and paste it on your Terminal screen.

     ```bash
       helm upgrade --install plane-app oci://ghcr.io/inomotech-foss/charts/paperplane --version 0.1.0 \
           --create-namespace \
           --namespace plane-ce \
           --set planeVersion=v0.1.0 \
           --set ingress.appHost="plane.example.com" \
           --set ingress.minioHost="plane-minio.example.com" \
           --set ingress.rabbitmqHost="plane-mq.example.com" \
           --set ingress.ingressClass=nginx \
           --timeout 10m \
           --wait \
           --wait-for-jobs
     ```

     > This is the basic setup required for Plane-CE. You can customize the default values for namespace and appname as needed. Additional settings can be configured by referring to the Configuration Settings section.

     Using a Custom StorageClass

     To specify a custom StorageClass for Plane-CE components, add the following options to the above `helm upgrade --install` command:

     ```bash
     --set postgres.storageClass=<your-storageclass-name>
     --set redis.storageClass=<your-storageclass-name>
     --set minio.storageClass=<your-storageclass-name>
     --set rabbitmq.storageClass=<your-storageclass-name>
     ```

   - Advance set-up

     For more control over your set-up, run the script below to download the `values.yaml` file and and edit using any editor like Vim or Nano.

     ```bash
     helm  show values oci://ghcr.io/inomotech-foss/charts/paperplane --version 0.1.0 > values.yaml
     vi values.yaml
     ```

     > See `Available customizations` for more details.

     After saving the `values.yaml` file, continue to be on the same Terminal window as on the previous steps, copy the code below, and paste it on your Terminal screen.

     ```bash
     helm upgrade --install plane-app oci://ghcr.io/inomotech-foss/charts/paperplane --version 0.1.0 \
         --create-namespace \
         --namespace plane-ce \
         -f values.yaml \
         --timeout 10m \
         --wait \
         --wait-for-jobs
     ```

## Migrating the Ingress Controller

The chart selects between two ingress templates based on `ingress.ingressClass`:

| `ingressClass` value           | Template rendered                | Resource kind                      |
| ------------------------------ | -------------------------------- | ---------------------------------- |
| `traefik` (or starts with it)  | `templates/ingress-traefik.yaml` | `traefik.io/v1alpha1 IngressRoute` |
| Any other value (e.g. `nginx`) | `templates/ingress.yaml`         | `networking.k8s.io/v1 Ingress`     |

The default value is `"traefik"`. If you previously relied on the implicit default without setting `ingressClass` explicitly, your cluster is running Traefik `IngressRoute` CRDs.

### Using Gateway API

Set `ingress.gatewayAPI.enabled=true` to create `gateway.networking.k8s.io/v1` `HTTPRoute`s instead of an `Ingress`/`IngressRoute` (`ingressClass` is then ignored). The routes attach to the existing `Gateway`s you provide. List more than one to span an HA Gateway pair:

```yaml
ingress:
  gatewayAPI:
    enabled: true
    parentRefs:
      - name: plane-gateway   # required
        namespace: gateway     # optional (defaults to the release namespace)
        sectionName: https     # optional listener name
```

The `Gateway` (listeners, TLS termination, request-body limits) is yours to manage, exactly as the ingress controller is in the other modes. The `ssl.*` values do not apply here.

### Switching from Traefik to a standard Ingress controller (e.g. nginx)

1. **Install your target ingress controller** if it is not already running (see Pre-requisites above).

2. **Update `ingress.ingressClass`** in your `values.yaml`:

   ```yaml
   ingress:
     ingressClass: "nginx"   # or whichever class your controller exposes
   ```

3. **Run `helm upgrade`**:

   ```bash
   helm upgrade plane-app oci://ghcr.io/inomotech-foss/charts/paperplane --version 0.1.0 \
     --namespace plane-ce \
     -f values.yaml \
     --wait
   ```

   After the upgrade the `IngressRoute` and `Middleware` resources are no longer rendered and will be orphaned — delete them manually:

   ```bash
   kubectl delete ingressroute -n plane-ce -l app.kubernetes.io/instance=plane-app
   kubectl delete middleware    -n plane-ce -l app.kubernetes.io/instance=plane-app
   ```

4. **Verify** that the new `Ingress` is admitted and routes traffic before removing the old Traefik resources.

### Switching from a standard Ingress controller to Traefik

1. **Install Traefik** with CRD support enabled (see Pre-requisites above).

2. **Update `ingress.ingressClass`**:

   ```yaml
   ingress:
     ingressClass: "traefik"
   ```

3. **Run `helm upgrade`**. The old `Ingress` resource is orphaned — delete it:

   ```bash
   kubectl delete ingress -n plane-ce <release-name>-ingress
   ```

### Key values controlling template selection

| Value                         | Default    | Effect                                                                                          |
| ----------------------------- | ---------- | ----------------------------------------------------------------------------------------------- |
| `ingress.enabled`             | `true`     | Master switch — set to `false` to render neither template.                                      |
| `ingress.appHost`             | _(empty)_  | Required for both templates; no ingress is rendered without it.                                 |
| `ingress.ingressClass`        | `traefik`  | Selects which template is active (see table above).                                             |
| `ingress.traefik.*`           | see values | Traefik-only settings (middleware body limit). Ignored when using the standard `Ingress`.       |
| `ingress.ingress_annotations` | `{}`       | Standard `Ingress` annotations. Ignored when `ingressClass` starts with `traefik`.             |

## Configuration Settings Available

### Plane Version

| Setting      | Default | Required | Description |
| ------------ | :-----: | :------: | ----------- |
| planeVersion | v1.3.1  |   Yes    |             |

### Postgress DB Setup

| Setting                    |              Default              | Required | Description                                                                                                                                                                                                                                                                                                                                                                             |
| -------------------------- | :-------------------------------: | :------: | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| postgres.local_setup       |               true                |          | Plane uses `postgres` as the primary database to store all the transactional data. This database can be hosted within kubernetes as part of helm chart deployment or can be used as hosted service remotely (e.g. aws rds or similar services). Set this to `true` when you choose to setup stateful deployment of `postgres`. Mark it as `false` when using a remotely hosted database |
| postgres.image             |       postgres:15.7-alpine        |          | Using this key, user must provide the docker image name to setup the stateful deployment of `postgres`. (must be set when `postgres.local_setup=true`)                                                                                                                                                                                                                                  |
| postgres.pullPolicy        |           IfNotPresent            |          | Using this key, user can set the pull policy for the stateful deployment of `postgres`. (must be set when `postgres.local_setup=true`)                                                                                                                                                                                                                                                  |
| postgres.servicePort       |               5432                |          | This key sets the default port number to be used while setting up stateful deployment of `postgres`.                                                                                                                                                                                                                                                                                    |
| postgres.volumeSize        |                5Gi                |          | While setting up the stateful deployment, while creating the persistant volume, volume allocation size need to be provided. This key helps you set the volume allocation size. Unit of this value must be in Mi (megabyte) or Gi (gigabyte)                                                                                                                                             |
| env.pgdb_username          |               plane               |          | Database credentials are requried to access the hosted stateful deployment of `postgres`. Use this key to set the username for the stateful deployment.                                                                                                                                                                                                                                 |
| env.pgdb_password          |               plane               |          | Database credentials are requried to access the hosted stateful deployment of `postgres`. Use this key to set the password for the stateful deployment.                                                                                                                                                                                                                                 |
| env.pgdb_name              |               plane               |          | Database name to be used while setting up stateful deployment of `Postgres`                                                                                                                                                                                                                                                                                                             |
| env.pgdb_remote_url        |                                   |          | Users can also decide to use the remote hosted database and link to Plane deployment. Ignoring all the above keys, set `postgres.local_setup` to `false` and set this key with remote connection url.                                                                                                                                                                                   |
| postgres.storageClass      | &lt;k8s-default-storage-class&gt; |          | Creating the persitant volumes for the stateful deployments needs the `storageClass` name. Set the correct value as per your kubernetes cluster configuration.                                                                                                                                                                                                                          |
| postgres.assign_cluster_ip |               false               |          | Set it to `true` if you want to assign `ClusterIP` to the service                                                                                                                                                                                                                                                                                                                       |
| postgres.nodeSelector      |                {}                 |          | This key allows you to set the node selector for the stateful deployment of `postgres`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                                                                                                                                                                                                |
| postgres.tolerations       |                []                 |          | This key allows you to set the tolerations for the stateful deployment of `postgres`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                                                                                                                                                                                      |
| postgres.affinity          |                {}                 |          | This key allows you to set the affinity rules for the stateful deployment of `postgres`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                                                                                                                                                                                            |
| postgres.labels | {} |  | This key allows you to set custom labels for the stateful deployment of `postgres`. This is useful for organizing and selecting resources in your Kubernetes cluster. |
| postgres.annotations | {} |  | This key allows you to set custom annotations for the stateful deployment of postgres. This is useful for adding metadata or configuration hints to your resources. |

### Redis/Valkey Setup

| Setting                 |              Default              | Required | Description                                                                                                                                                                                                                                                                                                                                                                     |
| ----------------------- | :-------------------------------: | :------: | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| redis.local_setup       |               true                |          | Plane uses `redis` to cache the session authentication and other static data. This database can be hosted within kubernetes as part of helm chart deployment or can be used as hosted service remotely (e.g. aws rds or similar services). Set this to `true` when you choose to setup stateful deployment of `redis`. Mark it as `false` when using a remotely hosted database |
| redis.image             |    valkey/valkey:7.2.5-alpine     |          | Using this key, user must provide the docker image name to setup the stateful deployment of `redis`. (must be set when `redis.local_setup=true`)                                                                                                                                                                                                                                |
| redis.pullPolicy        |           IfNotPresent            |          | Using this key, user can set the pull policy for the stateful deployment of `redis`. (must be set when `redis.local_setup=true`)                                                                                                                                                                                                                                                |
| redis.servicePort       |               6379                |          | This key sets the default port number to be used while setting up stateful deployment of `redis`.                                                                                                                                                                                                                                                                               |
| redis.volumeSize        |                1Gi                |          | While setting up the stateful deployment, while creating the persistant volume, volume allocation size need to be provided. This key helps you set the volume allocation size. Unit of this value must be in Mi (megabyte) or Gi (gigabyte)                                                                                                                                     |
| redis.appendonly        |               true                |          | Enables the Redis append-only log. Without it, keys written since the last snapshot are lost on restart, which drops OAuth tokens and makes every MCP client authorize again. |
| env.remote_redis_url    |                                   |          | Users can also decide to use the remote hosted database and link to Plane deployment. Ignoring all the above keys, set `redis.local_setup` to `false` and set this key with remote connection url.                                                                                                                                                                              |
| redis.storageClass      | &lt;k8s-default-storage-class&gt; |          | Creating the persitant volumes for the stateful deployments needs the `storageClass` name. Set the correct value as per your kubernetes cluster configuration.                                                                                                                                                                                                                  |
| redis.assign_cluster_ip |               false               |          | Set it to `true` if you want to assign `ClusterIP` to the service                                                                                                                                                                                                                                                                                                               |
| redis.nodeSelector      |                {}                 |          | This key allows you to set the node selector for the stateful deployment of `redis`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                                                                                                                                                                                           |
| redis.tolerations       |                []                 |          | This key allows you to set the tolerations for the stateful deployment of `redis`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                                                                                                                                                                                 |
| redis.affinity          |                {}                 |          | This key allows you to set the affinity rules for the stateful deployment of `redis`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                                                                                                                                                                                       |
| redis.labels | {} |  | This key allows you to set custom labels for the stateful deployment of `redis`. This is useful for organizing and selecting resources in your Kubernetes cluster. |
| redis.annotations | {} |  | This key allows you to set custom annotations for the stateful deployment of `redis`. This is useful for adding metadata or configuration hints to your resources. |


### RabbitMQ Setup

| Setting                        |              Default              | Required | Description                                                                                                                                                                                                                                                                                                                                |
| ------------------------------ | :-------------------------------: | :------: | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| rabbitmq.local_setup           |               true                |          | Plane uses `rabbitmq` as message queuing system. This can be hosted within kubernetes as part of helm chart deployment or can be used as hosted service remotely (e.g. aws mq or similar services). Set this to `true` when you choose to setup stateful deployment of `rabbitmq`. Mark it as `false` when using a remotely hosted service |
| rabbitmq.image                 | rabbitmq:3.13.6-management-alpine |          | Using this key, user must provide the docker image name to setup the stateful deployment of `rabbitmq`. (must be set when `rabbitmq.local_setup=true`)                                                                                                                                                                                     |
| rabbitmq.pullPolicy            |           IfNotPresent            |          | Using this key, user can set the pull policy for the stateful deployment of `rabbitmq`. (must be set when `rabbitmq.local_setup=true`)                                                                                                                                                                                                     |
| rabbitmq.servicePort           |               5672                |          | This key sets the default port number to be used while setting up stateful deployment of `rabbitmq`.                                                                                                                                                                                                                                       |
| rabbitmq.managementPort        |               15672               |          | This key sets the default management port number to be used while setting up stateful deployment of `rabbitmq`.                                                                                                                                                                                                                            |
| rabbitmq.volumeSize            |               100Mi               |          | While setting up the stateful deployment, while creating the persistant volume, volume allocation size need to be provided. This key helps you set the volume allocation size. Unit of this value must be in Mi (megabyte) or Gi (gigabyte)                                                                                                |
| rabbitmq.storageClass          | &lt;k8s-default-storage-class&gt; |          | Creating the persitant volumes for the stateful deployments needs the `storageClass` name. Set the correct value as per your kubernetes cluster configuration.                                                                                                                                                                             |
| rabbitmq.default_user          |               plane               |          | Credentials are requried to access the hosted stateful deployment of `rabbitmq`. Use this key to set the username for the stateful deployment.                                                                                                                                                                                             |
| rabbitmq.default_password      |               plane               |          | Credentials are requried to access the hosted stateful deployment of `rabbitmq`. Use this key to set the password for the stateful deployment.                                                                                                                                                                                             |
| rabbitmq.assign_cluster_ip     |               false               |          | Set it to `true` if you want to assign `ClusterIP` to the service                                                                                                                                                                                                                                                                          |
| rabbitmq.external_rabbitmq_url |                                   |          | Users can also decide to use the remote hosted service and link to Plane deployment. Ignoring all the above keys, set `rabbitmq.local_setup` to `false` and set this key with remote connection url.                                                                                                                                       |
| rabbitmq.nodeSelector          |                {}                 |          | This key allows you to set the node selector for the stateful deployment of `rabbitmq`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                                                                                                                                                   |
| rabbitmq.tolerations           |                []                 |          | This key allows you to set the tolerations for the stateful deployment of `rabbitmq`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                                                                                                                                         |
| rabbitmq.affinity              |                {}                 |          | This key allows you to set the affinity rules for the stateful deployment of `rabbitmq`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                                                                                                                                               |
| rabbitmq.labels | {} |  | This key allows you to set custom labels for the stateful deployment of `rabbitmq`. This is useful for organizing and selecting resources in your Kubernetes cluster. |
| rabbitmq.annotations | {} |  | This key allows you to set custom annotations for the stateful deployment of `rabbitmq`. This is useful for adding metadata or configuration hints to your resources. |

### Doc Store (Minio/S3) Setup

| Setting                      |              Default              | Required | Description                                                                                                                                                                                                                                                                                                                                              |
| ---------------------------- | :-------------------------------: | :------: | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| minio.local_setup            |               true                |          | Plane uses `minio` as the default file storage drive. This storage can be hosted within kubernetes as part of helm chart deployment or can be used as hosted service remotely (e.g. aws S3 or similar services). Set this to `true` when you choose to setup stateful deployment of `postgres`. Mark it as `false` when using a remotely hosted database |
| minio.image                  | docker.io/pgsty/minio:RELEASE.2026-08-04T00-00-00Z |          | Using this key, user must provide the docker image name to setup the stateful deployment of `minio`. A Job running the same image creates the `env.docstore_bucket` bucket with anonymous download access. (must be set when `minio.local_setup=true`) |
| minio.pullPolicy             |           IfNotPresent            |          | Using this key, user can set the pull policy for the stateful deployment of `minio`. (must be set when `minio.local_setup=true`)                                                                                                                                                                                                                         |
| minio.volumeSize             |                5Gi                |          | While setting up the stateful deployment, while creating the persistant volume, volume allocation size need to be provided. This key helps you set the volume allocation size. Unit of this value must be in Mi (megabyte) or Gi (gigabyte)                                                                                                              |
| minio.root_user              |               admin               |          | Storage credentials are requried to access the hosted stateful deployment of `minio`. Use this key to set the username for the stateful deployment.                                                                                                                                                                                                      |
| minio.root_password          |             password              |          | Storage credentials are requried to access the hosted stateful deployment of `minio`. Use this key to set the password for the stateful deployment.                                                                                                                                                                                                      |
| minio.env.minio_endpoint_ssl |               false               |          | (Optional) Env to enforce HTTPS when connecting to minio uploads bucket                                                                                                                                                                                                                                                                                  |
| env.docstore_bucket          |              uploads              |   Yes    | Storage bucket name is required as part of configuration. This is where files will be uploaded irrespective of if you are using `Minio` or external `S3` (or compatible) storage service                                                                                                                                                                 |
| env.doc_upload_size_limit    |              5242880              |   Yes    | Document Upload Size Limit (default to 5Mb)                                                                                                                                                                                                                                                                                                              |
| env.aws_access_key           |                                   |          | External `S3` (or compatible) storage service provides `access key` for the application to connect and do the necessary upload/download operations. To be provided when `minio.local_setup=false`                                                                                                                                                        |
| env.aws_secret_access_key    |                                   |          | External `S3` (or compatible) storage service provides `secret access key` for the application to connect and do the necessary upload/download operations. To be provided when `minio.local_setup=false`                                                                                                                                                 |
| env.aws_region               |                                   |          | External `S3` (or compatible) storage service providers creates any buckets in user selected region. This is also shared with the user as `region` for the application to connect and do the necessary upload/download operations. To be provided when `minio.local_setup=false`                                                                         |
| env.aws_s3_endpoint_url      |                                   |          | External `S3` (or compatible) storage service providers shares a `endpoint_url` for the integration purpose for the application to connect and do the necessary upload/download operations. To be provided when `minio.local_setup=false`                                                                                                                |
| minio.storageClass           | &lt;k8s-default-storage-class&gt; |          | Creating the persitant volumes for the stateful deployments needs the `storageClass` name. Set the correct value as per your kubernetes cluster configuration.                                                                                                                                                                                           |
| minio.assign_cluster_ip      |               false               |          | Set it to `true` if you want to assign `ClusterIP` to the service                                                                                                                                                                                                                                                                                        |
| minio.nodeSelector           |                {}                 |          | This key allows you to set the node selector for the stateful deployment of `minio`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                                                                                                                                                                    |
| minio.tolerations            |                []                 |          | This key allows you to set the tolerations for the stateful deployment of `minio`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                                                                                                                                                          |
| minio.affinity               |                {}                 |          | This key allows you to set the affinity rules for the stateful deployment of `minio`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                                                                                                                                                                |
| minio.labels | {} |  | This key allows you to set custom labels for the stateful deployment of `minio`. This is useful for organizing and selecting resources in your Kubernetes cluster. |
| minio.annotations | {} |  | This key allows you to set custom annotations for the stateful deployment of `minio`. This is useful for adding metadata or configuration hints to your resources. |
| minio.externalProxy.enabled | false |  | Serve an external S3-compatible store through the app's own origin. See below. Requires `minio.local_setup=false` |
| minio.externalProxy.service.name |  | Yes if `externalProxy.enabled` | Name of the Service fronting the external store |
| minio.externalProxy.service.port | 80 |  | Port of that Service |
| minio.externalProxy.service.namespace |  |  | Namespace of that Service. Defaults to the release namespace. Gateway API only (see below) |

#### External S3-compatible stores

Assets are handed to the browser as presigned S3 requests signed against
`env.aws_s3_endpoint_url`. That only works for a browser-reachable endpoint (AWS
S3, R2, ...), not for a self-hosted store on a cluster-internal address.

Set `minio.externalProxy` for those. The chart routes `/<env.docstore_bucket>` on
`ingress.appHost` to the store's Service and the app signs against `appHost`, so
assets stay same-origin and the store needs no CORS setup.

```yaml
minio:
  local_setup: false
  externalProxy:
    enabled: true
    service:
      name: seaweedfs-s3
      port: 8333
      namespace: seaweedfs
env:
  docstore_bucket: uploads
  aws_access_key: "..."
  aws_secret_access_key: "..."
  aws_s3_endpoint_url: http://seaweedfs-s3.seaweedfs.svc:8333
  aws_region: us-east-1
```

Keep `env.aws_s3_endpoint_url` on the internal address, it is still used for
server-side access.

`service.namespace` works with Gateway API and Traefik `IngressRoute` but not with
a plain Ingress, which cannot reference another namespace. With Gateway API the
store's namespace also needs a `ReferenceGrant` for `HTTPRoute` from the release
namespace.

### Web Deployment

| Setting               |                   Default                   | Required | Description                                                                                                                                                                                                     |
| --------------------- | :-----------------------------------------: | :------: | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| web.replicas          |                      1                      |   Yes    | Kubernetes helps you with scaling up/down the deployments. You can run 1 or more pods for each deployment. This key helps you setting up number of replicas you want to run for this deployment. It must be >=1 |
| web.memoryLimit       |                   1000Mi                    |          | Every deployment in kubernetes can be set to use maximum memory they are allowed to use. This key sets the memory limit for this deployment to use.                                                             |
| web.cpuLimit          |                    500m                     |          | Every deployment in kubernetes can be set to use maximum cpu they are allowed to use. This key sets the cpu limit for this deployment to use.                                                                   |
| web.memoryRequest     |                    50Mi                     |          | Every deployment in kubernetes can be set to use minimum memory they are allowed to use. This key sets the memory request for this deployment to use.                                                           |
| web.cpuRequest        |                     50m                     |          | Every deployment in kubernetes can be set to use minimum cpu they are allowed to use. This key sets the cpu request for this deployment to use.                                                                 |
| web.image             | ghcr.io/inomotech-foss/paperplane-frontend |          | This deployment needs a preconfigured docker image to function. Docker image name is provided by the owner and must not be changed for this deployment                                                          |
| web.pullPolicy        |                   Always                    |          | Using this key, user can set the pull policy for the deployment of `web`.                                                                                                                                       |
| web.assign_cluster_ip |                    false                    |          | Set it to `true` if you want to assign `ClusterIP` to the service                                                                                                                                               |
| web.nodeSelector      |                     {}                      |          | This key allows you to set the node selector for the deployment of `web`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                                      |
| web.tolerations       |                     []                      |          | This key allows you to set the tolerations for the deployment of `web`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                            |
| web.affinity          |                     {}                      |          | This key allows you to set the affinity rules for the deployment of `web`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                                  |
| web.labels | {} |  | Custom labels to add to the web deployment |
| web.annotations | {} |  | Custom annotations to add to the web deployment |

### Space Deployment

| Setting                 |                 Default                  | Required | Description                                                                                                                                                                                                     |
| ----------------------- | :--------------------------------------: | :------: | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| space.replicas          |                    1                     |   Yes    | Kubernetes helps you with scaling up/down the deployments. You can run 1 or more pods for each deployment. This key helps you setting up number of replicas you want to run for this deployment. It must be >=1 |
| space.memoryLimit       |                  1000Mi                  |          | Every deployment in kubernetes can be set to use maximum memory they are allowed to use. This key sets the memory limit for this deployment to use.                                                             |
| space.cpuLimit          |                   500m                   |          | Every deployment in kubernetes can be set to use maximum cpu they are allowed to use. This key sets the cpu limit for this deployment to use.                                                                   |
| space.memoryRequest     |                   50Mi                   |          | Every deployment in kubernetes can be set to use minimum memory they are allowed to use. This key sets the memory request for this deployment to use.                                                           |
| space.cpuRequest        |                   50m                    |          | Every deployment in kubernetes can be set to use minimum cpu they are allowed to use. This key sets the cpu request for this deployment to use.                                                                 |
| space.image             | ghcr.io/inomotech-foss/paperplane-space |          | This deployment needs a preconfigured docker image to function. Docker image name is provided by the owner and must not be changed for this deployment                                                          |
| space.pullPolicy        |                  Always                  |          | Using this key, user can set the pull policy for the deployment of `space`.                                                                                                                                     |
| space.assign_cluster_ip |                  false                   |          | Set it to `true` if you want to assign `ClusterIP` to the service                                                                                                                                               |
| space.nodeSelector      |                    {}                    |          | This key allows you to set the node selector for the deployment of `space`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                                    |
| space.tolerations       |                    []                    |          | This key allows you to set the tolerations for the deployment of `space`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                          |
| space.affinity          |                    {}                    |          | This key allows you to set the affinity rules for the deployment of `space`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                                |
| space.labels | {} |  | Custom labels to add to the space deployment |
| space.annotations | {} |  | Custom annotations to add to the space deployment |

### Admin Deployment

| Setting                 |                 Default                  | Required | Description                                                                                                                                                                                                     |
| ----------------------- | :--------------------------------------: | :------: | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| admin.replicas          |                    1                     |   Yes    | Kubernetes helps you with scaling up/down the deployments. You can run 1 or more pods for each deployment. This key helps you setting up number of replicas you want to run for this deployment. It must be >=1 |
| admin.memoryLimit       |                  1000Mi                  |          | Every deployment in kubernetes can be set to use maximum memory they are allowed to use. This key sets the memory limit for this deployment to use.                                                             |
| admin.cpuLimit          |                   500m                   |          | Every deployment in kubernetes can be set to use maximum cpu they are allowed to use. This key sets the cpu limit for this deployment to use.                                                                   |
| admin.memoryRequest     |                   50Mi                   |          | Every deployment in kubernetes can be set to use minimum memory they are allowed to use. This key sets the memory request for this deployment to use.                                                           |
| admin.cpuRequest        |                   50m                    |          | Every deployment in kubernetes can be set to use minimum cpu they are allowed to use. This key sets the cpu request for this deployment to use.                                                                 |
| admin.image             | ghcr.io/inomotech-foss/paperplane-admin |          | This deployment needs a preconfigured docker image to function. Docker image name is provided by the owner and must not be changed for this deployment                                                          |
| admin.pullPolicy        |                  Always                  |          | Using this key, user can set the pull policy for the deployment of `admin`.                                                                                                                                     |
| admin.assign_cluster_ip |                  false                   |          | Set it to `true` if you want to assign `ClusterIP` to the service                                                                                                                                               |
| admin.nodeSelector      |                    {}                    |          | This key allows you to set the node selector for the deployment of `admin`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                                    |
| admin.tolerations       |                    []                    |          | This key allows you to set the tolerations for the deployment of `admin`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                          |
| admin.affinity          |                    {}                    |          | This key allows you to set the affinity rules for the deployment of `admin`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                                |
| admin.labels | {} |  | Custom labels to add to the admin deployment |
| admin.annotations | {} |  | Custom annotations to add to the admin deployment |

### Live Service Deployment

| Setting                |                 Default                 | Required | Description                                                                                                                                                                                                     |
| ---------------------- | :-------------------------------------: | :------: | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| live.replicas          |                    1                    |   Yes    | Kubernetes helps you with scaling up/down the deployments. You can run 1 or more pods for each deployment. This key helps you setting up number of replicas you want to run for this deployment. It must be >=1 |
| live.memoryLimit       |                 1000Mi                  |          | Every deployment in kubernetes can be set to use maximum memory they are allowed to use. This key sets the memory limit for this deployment to use.                                                             |
| live.cpuLimit          |                  500m                   |          | Every deployment in kubernetes can be set to use maximum cpu they are allowed to use. This key sets the cpu limit for this deployment to use.                                                                   |
| live.memoryRequest     |                  50Mi                   |          | Every deployment in kubernetes can be set to use minimum memory they are allowed to use. This key sets the memory request for this deployment to use.                                                           |
| live.cpuRequest        |                   50m                   |          | Every deployment in kubernetes can be set to use minimum cpu they are allowed to use. This key sets the cpu request for this deployment to use.                                                                 |
| live.image             | ghcr.io/inomotech-foss/paperplane-live |          | This deployment needs a preconfigured docker image to function. Docker image name is provided by the owner and must not be changed for this deployment                                                          |
| live.pullPolicy        |                 Always                  |          | Using this key, user can set the pull policy for the deployment of `live`.                                                                                                                                      |
| live.assign_cluster_ip |                  false                  |          | Set it to `true` if you want to assign `ClusterIP` to the service                                                                                                                                               |
| live.nodeSelector      |                   {}                    |          | This key allows you to set the node selector for the deployment of `live`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                                     |
| live.tolerations       |                   []                    |          | This key allows you to set the tolerations for the deployment of `live`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                           |
| live.affinity          |                   {}                    |          | This key allows you to set the affinity rules for the deployment of `live`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                                 |
| live_server_secret_key |   htbqvBJAgpm9bzvf3r4urJer0ENReatceh    |   Yes    | This key sets the secret key for the live server. This is required for secure communication and authentication in the live server component.                                                                    |
| live.labels | {} |  | Custom labels to add to the live deployment |
| live.annotations | {} |  | Custom annotations to add to the live deployment |

### API Deployment

| Setting                |                  Default                   | Required | Description                                                                                                                                                                                                     |
| ---------------------- | :----------------------------------------: | :------: | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| api.replicas           |                     1                      |   Yes    | Kubernetes helps you with scaling up/down the deployments. You can run 1 or more pods for each deployment. This key helps you setting up number of replicas you want to run for this deployment. It must be >=1 |
| api.memoryLimit        |                   1000Mi                   |          | Every deployment in kubernetes can be set to use maximum memory they are allowed to use. This key sets the memory limit for this deployment to use.                                                             |
| api.cpuLimit           |                    500m                    |          | Every deployment in kubernetes can be set to use maximum cpu they are allowed to use. This key sets the cpu limit for this deployment to use.                                                                   |
| api.memoryRequest      |                   512Mi                    |          | Every deployment in kubernetes can be set to use minimum memory they are allowed to use. This key sets the memory request for this deployment to use.                                                           |
| api.cpuRequest         |                    50m                     |          | Every deployment in kubernetes can be set to use minimum cpu they are allowed to use. This key sets the cpu request for this deployment to use.                                                                 |
| api.image              | ghcr.io/inomotech-foss/paperplane-backend |          | This deployment needs a preconfigured docker image to function. Docker image name is provided by the owner and must not be changed for this deployment                                                          |
| api.pullPolicy         |                   Always                   |          | Using this key, user can set the pull policy for the deployment of `api`.                                                                                                                                       |
| env.sentry_dsn         |                                            |          | (optional) API service deployment comes with some of the preconfigured integration. Sentry is one among those. Here user can set the Sentry provided DSN for this integration.                                  |
| env.sentry_environment |                                            |          | (optional) API service deployment comes with some of the preconfigured integration. Sentry is one among those. Here user can set the Sentry environment name (as configured in Sentry) for this integration.    |
| env.api_key_rate_limit |                 60/minute                  |          | (optional) User can set the maximum number of requests the API can handle in a given time frame.                                                                                                                |
| env.num_proxies        |                     1                      |          | Number of proxies in front of the API that append to `X-Forwarded-For`. Rate limits use the client IP that many entries from the end. 1 covers the chart's ingress or Gateway. Add one per load balancer or CDN in front of it that also appends the header. |
| api.assign_cluster_ip  |                   false                    |          | Set it to `true` if you want to assign `ClusterIP` to the service                                                                                                                                               |
| api.nodeSelector       |                     {}                     |          | This key allows you to set the node selector for the deployment of `api`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                                      |
| api.tolerations        |                     []                     |          | This key allows you to set the tolerations for the deployment of `api`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                            |
| api.affinity           |                     {}                     |          | This key allows you to set the affinity rules for the deployment of `api`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                                  |
| api.labels | {} |  | Custom labels to add to the API deployment |
| api.annotations | {} |  | Custom annotations to add to the API deployment |

### Worker Deployment

| Setting              |                  Default                   | Required | Description                                                                                                                                                                                                     |
| -------------------- | :----------------------------------------: | :------: | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| worker.replicas      |                     1                      |   Yes    | Kubernetes helps you with scaling up/down the deployments. You can run 1 or more pods for each deployment. This key helps you setting up number of replicas you want to run for this deployment. It must be >=1 |
| worker.concurrency   |                     4                      |          | Number of celery child processes. Left unset, celery forks one per node core regardless of the CPU limit.                                                                    |
| worker.memoryLimit   |                   2000Mi                   |          | Every deployment in kubernetes can be set to use maximum memory they are allowed to use. This key sets the memory limit for this deployment to use.                                                             |
| worker.cpuLimit      |                    500m                    |          | Every deployment in kubernetes can be set to use maximum cpu they are allowed to use. This key sets the cpu limit for this deployment to use.                                                                   |
| worker.memoryRequest |                   512Mi                    |          | Every deployment in kubernetes can be set to use minimum memory they are allowed to use. This key sets the memory request for this deployment to use.                                                           |
| worker.cpuRequest    |                    50m                     |          | Every deployment in kubernetes can be set to use minimum cpu they are allowed to use. This key sets the cpu request for this deployment to use.                                                                 |
| worker.image         | ghcr.io/inomotech-foss/paperplane-backend |          | This deployment needs a preconfigured docker image to function. Docker image name is provided by the owner and must not be changed for this deployment                                                          |
| worker.nodeSelector  |                     {}                     |          | This key allows you to set the node selector for the deployment of `worker`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                                   |
| worker.tolerations   |                     []                     |          | This key allows you to set the tolerations for the deployment of `worker`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                         |
| worker.affinity      |                     {}                     |          | This key allows you to set the affinity rules for the deployment of `worker`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                               |
| worker.labels | {} |  | Custom labels to add to the worker deployment |
| worker.annotations | {} |  | Custom annotations to add to the worker deployment |

### Beat-Worker deployment

| Setting                  |                  Default                   | Required | Description                                                                                                                                                                                                     |
| ------------------------ | :----------------------------------------: | :------: | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| beatworker.replicas      |                     1                      |   Yes    | Kubernetes helps you with scaling up/down the deployments. You can run 1 or more pods for each deployment. This key helps you setting up number of replicas you want to run for this deployment. It must be >=1 |
| beatworker.memoryLimit   |                   1000Mi                   |          | Every deployment in kubernetes can be set to use maximum memory they are allowed to use. This key sets the memory limit for this deployment to use.                                                             |
| beatworker.cpuLimit      |                    500m                    |          | Every deployment in kubernetes can be set to use maximum cpu they are allowed to use. This key sets the cpu limit for this deployment to use.                                                                   |
| beatworker.memoryRequest |                   256Mi                    |          | Every deployment in kubernetes can be set to use minimum memory they are allowed to use. This key sets the memory request for this deployment to use.                                                           |
| beatworker.cpuRequest    |                    50m                     |          | Every deployment in kubernetes can be set to use minimum cpu they are allowed to use. This key sets the cpu request for this deployment to use.                                                                 |
| beatworker.image         | ghcr.io/inomotech-foss/paperplane-backend |          | This deployment needs a preconfigured docker image to function. Docker image name is provided by the owner and must not be changed for this deployment                                                          |
| beatworker.nodeSelector  |                     {}                     |          | This key allows you to set the node selector for the deployment of `beatworker`. This is useful when you want to run the deployment on specific nodes in your Kubernetes cluster.                               |
| beatworker.tolerations   |                     []                     |          | This key allows you to set the tolerations for the deployment of `beatworker`. This is useful when you want to run the deployment on nodes with specific taints in your Kubernetes cluster.                     |
| beatworker.affinity      |                     {}                     |          | This key allows you to set the affinity rules for the deployment of `beatworker`. This is useful when you want to control how pods are scheduled on nodes in your Kubernetes cluster.                           |
| beatworker.labels | {} |  | Custom labels to add to the beat-worker deployment |
| beatworker.annotations | {} |  | Custom annotations to add to the beat-worker deployment |

### MCP Deployment

The MCP server exposes Plane to AI clients over the Model Context Protocol. It
is off by default. Turning it on takes one setting:

```yaml
mcp:
  enabled: true
secretGenerator:
  enabled: true
```

The generator mints the OAuth credentials, and the API registers the
application on start with both redirect URIs derived from `ingress.appHost`.
Nothing has to be registered in god mode first. The credentials are reused on
every upgrade, so grants users have already given survive.

To bring your own client instead, set `mcp.oauth.clientId` and
`mcp.oauth.clientSecret` (or `mcp.oauth.existingSecret`); the API registers that
pair and the generator stays out of it. Either way the application is owned by
the chart and reverts on the next deploy if it is edited in god mode.

Clients connect to `https://<appHost>/mcp/http/mcp`. The legacy SSE transport is
at `/mcp/sse` and has its own callback, which is why two are registered.

Authorization runs through the browser. Each user picks which of their
workspaces the client may reach, and the server refuses any other.

| Setting | Default | Required | Description |
| --- | :---: | :---: | --- |
| mcp.enabled | false | | Deploy the MCP server and route `/mcp` to it |
| mcp.oauth.appName | Plane MCP | | Name the application appears under in god mode |
| mcp.oauth.clientId | | | Client id to register. Leave empty to have the chart mint one |
| mcp.oauth.clientSecret | | | Client secret to register. Leave empty to have the chart mint one |
| mcp.oauth.existingSecret | | | Name of an existing secret holding `PLANE_OAUTH_PROVIDER_CLIENT_ID` and `PLANE_OAUTH_PROVIDER_CLIENT_SECRET`. Takes precedence over the two above |
| mcp.allowedRedirectUris | [] | | Extra redirect URI patterns for MCP clients, on top of the built-in list for Claude, Cursor, VS Code and ChatGPT |
| mcp.logUserInfo | false | | Include the calling user's display name in logs. Leave off to keep PII out |
| mcp.redisDb | 1 | | Redis database for OAuth client registrations and tokens when `redis.local_setup` is true. Must not be `0`, which the API flushes on every start. With a remote Redis, set `REDIS_URL` through `mcp.extraEnv` instead, pointing at a database other than the one in `env.remote_redis_url` |
| mcp.replicas | 1 | Yes | Number of pods to run |
| mcp.memoryLimit | 1000Mi | | Memory limit |
| mcp.cpuLimit | 500m | | CPU limit |
| mcp.memoryRequest | 128Mi | | Memory request |
| mcp.cpuRequest | 50m | | CPU request |
| mcp.image | ghcr.io/inomotech-foss/paperplane-mcp | | Image for this deployment |
| mcp.pullPolicy | Always | | Pull policy |
| mcp.assign_cluster_ip | false | | Set to `true` to assign a `ClusterIP` to the service |
| mcp.nodeSelector | {} | | Node selector for the deployment |
| mcp.tolerations | [] | | Tolerations for the deployment |
| mcp.affinity | {} | | Affinity rules for the deployment |
| mcp.labels | {} | | Custom labels to add to the deployment |
| mcp.annotations | {} | | Custom annotations to add to the deployment |

`ingress.appHost` is required when `mcp.enabled` is true: the OAuth flow sends
the browser to that host, so it has to be publicly reachable.

### Ingress and SSL Setup

| Setting                     |                          Default                          | Required | Description                                                                                                                                                                                                                                                                                                                                                                                                               |
| --------------------------- | :-------------------------------------------------------: | :------: | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ingress.enabled             |                           true                            |          | Ingress setup in kubernetes is a common practice to expose application to the intended audience. Set it to `false` if you are using external ingress providers like `Cloudflare`                                                                                                                                                                                                                                          |
| ingress.appHost             |                     plane.example.com                     |   Yes    | The fully-qualified domain name (FQDN) in the format `sudomain.domain.tld` or `domain.tld` that the license is bound to. It is also attached to your `ingress` host to access Plane.                                                                                                                                                                                                                                      |
| ingress.minioHost           |                                                           |          | Based on above configuration, if you want to expose the `minio` web console to set of users, use this key to set the `host` mapping or leave it as `EMPTY` to not expose interface.                                                                                                                                                                                                                                       |
| ingress.rabbitmqHost        |                                                           |          | Based on above configuration, if you want to expose the `rabbitmq` web console to set of users, use this key to set the `host` mapping or leave it as `EMPTY` to not expose interface.                                                                                                                                                                                                                                    |
| ingress.ingressClass        |                          traefik                          |   Yes    | Set to `traefik` (or a name starting with `traefik`) to use native Traefik `IngressRoute` CRDs. Set to `nginx` (or any other class) to use a standard `networking.k8s.io/v1 Ingress` resource. |
| ingress.ingress_annotations | `{ "nginx.ingress.kubernetes.io/proxy-body-size": "5m" }` |          | Annotations applied to the standard `Ingress` resource. **Only used when `ingressClass` is not `traefik`.** When Traefik is selected, use `ingress.traefik.maxRequestBodyBytes` to control request body size instead. |
| ingress.traefik.maxRequestBodyBytes | `20971520` |          | Maximum allowed request body size in bytes for Traefik's buffering middleware (default: 20 MiB). Keep it at or above `env.doc_upload_size_limit`. Only used when `ingressClass` starts with `traefik`. |
| ssl.createIssuer            |                           false                           |          | Kubernets cluster setup supports creating `issuer` type resource. After deployment, this is step towards creating secure access to the ingress url. Issuer is required for you generate SSL certifiate. Kubernetes can be configured to use any of the certificate authority to generate SSL (depending on CertManager configuration). Set it to `true` to create the issuer. Applicable only when `ingress.enabled=true` |
| ssl.issuer                  |                           http                            |          | CertManager configuration allows user to create issuers using `http` or any of the other DNS Providers like `cloudflare`, `digitalocean`, etc. As of now Plane supports `http`, `cloudflare`, `digitalocean`                                                                                                                                                                                                              |
| ssl.token                   |                                                           |          | To create issuers using DNS challenge, set the issuer api token of dns provider like cloudflare`or`digitalocean`(not required for http)                                                                                                                                                                                                                                                                                   |
| ssl.server                  |     <https://acme-v02.api.letsencrypt.org/directory>      |          | Issuer creation configuration need the certificate generation authority server url. Default URL is the `Let's Encrypt` server                                                                                                                                                                                                                                                                                             |
| ssl.email                   |                    <plane@example.com>                    |          | Certificate generation authority needs a valid email id before generating certificate. Required when `ssl.createIssuer=true`                                                                                                                                                                                                                                                                                              |
| ssl.generateCerts           |                           false                           |          | After creating the issuers, user can still not create the certificate untill sure of configuration. Setting this to `true` will try to generate SSL certificate and associate with ingress. Applicable only when `ingress.enabled=true` and `ssl.createIssuer=true`                                                                                                                                                       |
| ssl.tls_secret_name         |                                                           |          | If you have a custom TLS secret name, set this to the name of the secret. Applicable only when `ingress.enabled=true` and `ssl.createIssuer=false`                                                                                                                                                                                                                                                                        |

#### Using Traefik as the ingress controller

When `ingress.ingressClass` starts with `traefik`, the chart deploys native Traefik CRDs instead of a standard `Ingress` resource:

- **`IngressRoute`** (`traefik.io/v1alpha1`) — routes traffic to each Plane service via `Host` + `PathPrefix` rules on the `websecure` entrypoint
- **`Middleware`** (`traefik.io/v1alpha1`) — enforces a request body size limit on every route (default 20 MiB, configurable via `ingress.traefik.maxRequestBodyBytes`)

This requires the Traefik Helm chart to be installed with `providers.kubernetesCRD.enabled=true` (enabled by default in Traefik v3), as shown in the pre-requisites above.

**Switching between controllers**

```yaml
# Traefik — uses native IngressRoute CRDs
ingress:
  ingressClass: 'traefik'

# nginx — uses standard networking.k8s.io/v1 Ingress
ingress:
  ingressClass: 'nginx'
```

**TLS**

The `IngressRoute` always references a TLS secret. Provide it via `ssl.tls_secret_name`, or let cert-manager generate it by setting `ssl.createIssuer=true` and `ssl.generateCerts=true` (the chart will create the secret named `<release>-ssl-cert` automatically).

```yaml
ssl:
  tls_secret_name: "my-tls-secret"   # bring your own secret
  # — OR —
  createIssuer: true
  generateCerts: true
  issuer: http
  email: you@example.com
```

### Common Environment Settings

| Setting                    |                      Default                       | Required | Description                                                                                                                                                                      |
| -------------------------- | :------------------------------------------------: | :------: | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| env.secret_key             | 60gp0byfz2dvffa45cxl20p1scy9xbpf6d8c5y0geejgkyp1b5 |   Yes    | This must a random string which is used for hashing/encrypting the sensitive data within the application. Once set, changing this might impact the already hashed/encrypted data |
| env.default_cluster_domain |                   cluster.local                    |   Yes    | Set this value as configured in your kubernetes cluster. `cluster.local` is usally the default in most cases.                                                                    |

## External Secrets Config

To configure the external secrets for your application, you need to define specific environment variables for each secret category. Below is a list of the required secrets and their respective environment variables.

| Secret Name              | Env Var Name            | Required                                | Description                                 | Example Value                                                                                                                                                                                        |
| ------------------------ | :---------------------- | :-------------------------------------- | :------------------------------------------ | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| rabbitmq_existingSecret  | `RABBITMQ_DEFAULT_USER` | Required if `rabbitmq.local_setup=true` | The default RabbitMQ user                   | `plane`                                                                                                                                                                                              |
|                          | `RABBITMQ_DEFAULT_PASS` | Required if `rabbitmq.local_setup=true` | The default RabbitMQ password               | `plane`                                                                                                                                                                                              |
| pgdb_existingSecret      | `POSTGRES_PASSWORD`     | Required if `postgres.local_setup=true` | Password for PostgreSQL database            | `plane`                                                                                                                                                                                              |
|                          | `POSTGRES_DB`           | Required if `postgres.local_setup=true` | Name of the PostgreSQL database             | `plane`                                                                                                                                                                                              |
|                          | `POSTGRES_USER`         | Required if `postgres.local_setup=true` | PostgreSQL user                             | `plane`                                                                                                                                                                                              |
| doc_store_existingSecret | `USE_MINIO`             | Yes                                     | Flag to enable MinIO as the storage backend | `1`                                                                                                                                                                                                  |
|                          | `MINIO_ROOT_USER`       | Yes                                     | MinIO root user                             | `admin`                                                                                                                                                                                              |
|                          | `MINIO_ROOT_PASSWORD`   | Yes                                     | MinIO root password                         | `password`                                                                                                                                                                                           |
|                          | `AWS_ACCESS_KEY_ID`     | Yes                                     | AWS Access Key ID                           | `your_aws_key`                                                                                                                                                                                       |
|                          | `AWS_SECRET_ACCESS_KEY` | Yes                                     | AWS Secret Access Key                       | `your_aws_secret`                                                                                                                                                                                    |
|                          | `AWS_S3_BUCKET_NAME`    | Yes                                     | AWS S3 Bucket Name                          | `your_bucket_name`                                                                                                                                                                                   |
|                          | `AWS_S3_ENDPOINT_URL`   | Yes                                     | Endpoint URL for AWS S3 or MinIO            | `http://plane-minio.plane-ns.svc.cluster.local:9000`                                                                                                                                                 |
|                          | `AWS_REGION`            | Optional                                | AWS region where your S3 bucket is located  | `your_aws_region`                                                                                                                                                                                    |
|                          | `FILE_SIZE_LIMIT`       | Yes                                     | Limit for file uploads in your system       | `5MB`                                                                                                                                                                                                |
| app_env_existingSecret   | `SECRET_KEY`            | Yes                                     | Random secret key                           | `60gp0byfz2dvffa45cxl20p1scy9xbpf6d8c5y0geejgkyp1b5`                                                                                                                                                 |
|                          | `REDIS_URL`             | Yes                                     | Redis URL                                   | `redis://plane-redis.plane-ns.svc.cluster.local:6379/`                                                                                                                                               |
|                          | `DATABASE_URL`          | Yes                                     | PostgreSQL connection URL                   | **k8s service example**: `postgresql://plane:plane@plane-pgdb.plane-ns.svc.cluster.local:5432/plane` <br> <br>**external service example**: `postgresql://username:password@your-db-host:5432/plane` |
|                          | `AMQP_URL`              | Yes                                     | RabbitMQ connection URL                     | **k8s service example**: `amqp://plane:plane@plane-rabbitmq.plane-ns.svc.cluster.local:5672/` <br> <br> **external service example**: `amqp://username:password@your-rabbitmq-host:5672/`            |
| live_env_existingSecret  | `REDIS_URL`             | Yes                                     | Redis URL                                   | `redis://plane-redis.plane-ns.svc.cluster.local:6379/`                                                                                                                                               |

### Single variables from an existing secret

The options above replace a whole secret. To map one variable from a secret whose
key names differ, use `extraEnv` on `api` (also applied to the migrator job),
`worker`, `beatworker` or `live`. It takes precedence over `envFrom`.

```yaml
api:
  extraEnv:
    - name: DATABASE_URL
      valueFrom:
        secretKeyRef:
          name: my-db-app
          key: uri
```

## Generated Secrets

The chart ships with insecure built-in defaults for the internal secrets (the
Django `SECRET_KEY`, the live-server key, and the passwords for the bundled
Postgres/RabbitMQ/MinIO). Set `secretGenerator.enabled=true` to replace them
with random values instead of setting each one by hand:

```yaml
secretGenerator:
  enabled: true
```

When enabled, a `pre-install`/`pre-upgrade` hook job generates the values on the
first install and stores them in the `<release>-generated-secrets` Secret. Later
upgrades reuse the stored values, so sessions and the bundled datastores keep
working. Passwords are only generated for services running in `local_setup`
mode; when a service is external its credentials come from `env`/`external_secrets`
as before.

| Key                                            | Applies when                     |
| ---------------------------------------------- | -------------------------------- |
| `SECRET_KEY`, `LIVE_SERVER_SECRET_KEY`         | always                           |
| `POSTGRES_PASSWORD`, `DATABASE_URL`            | `postgres.local_setup=true`      |
| `RABBITMQ_DEFAULT_PASS`, `AMQP_URL`            | `rabbitmq.local_setup=true`      |
| `MINIO_ROOT_PASSWORD`, `AWS_SECRET_ACCESS_KEY` | `minio.local_setup=true`         |

The hook needs a namespaced Role that allows it to create and patch that one
Secret; the chart provisions it (plus a dedicated ServiceAccount) as part of the
same hook. The Secret is not owned by the Helm release, so it survives
`helm uninstall`; delete it manually if you want a reinstall to generate fresh
values.

Do not enable this on a release that already has data in the bundled
Postgres/RabbitMQ/MinIO volumes: the newly generated passwords will not match the
credentials those volumes were initialized with. Either enable it on a fresh
install, or pre-create `<release>-generated-secrets` with the existing values
first. Leave it disabled if you manage these secrets through `external_secrets`.

`secretGenerator.image` sets the kubectl image the hook runs (it needs a shell).

## Declarative Provisioning

`provision` lets you configure authentication and the first instance admin from
chart values instead of the god-mode admin UI. Keys you declare here are
reconciled into the instance configuration on every deploy, so the chart is the
source of truth for them. Anything you do not declare stays editable in the UI.

Editing a chart-managed value in the UI is reverted on the next deploy. That is
the intended behavior; manage a value in one place, not both.

```yaml
provision:
  enabled: true
  instanceName: "Acme Plane"
  telemetry: false
  # Each email becomes an SSO admin user and the setup wizard is skipped.
  adminEmails:
    - alice@acme.com
  auth:
    magicLink: true
    oidc:
      enabled: true
      providerName: "Entra"
      issuer: "https://login.microsoftonline.com/<tenant>/v2.0"
      trustEmail: true
      clientId: "<client-id>"
      clientSecret: "<client-secret>"
```

### Sensitive values from mounted files (CSI)

Instead of inlining OIDC values, mount them as files and list them under
`oidc.files` (keyed by environment variable name, valued by file path). The app
reads each value from its file (via the `<NAME>_FILE` convention), so no Secret
is written by the chart and no Secrets Store CSI `secretObjects` sync is needed.
Mount the `SecretProviderClass` volume through `api.extraVolumes`/`api.extraVolumeMounts`.
Setting both an inline value and a file for the same option is rejected.

```yaml
provision:
  enabled: true
  auth:
    oidc:
      enabled: true
      files:
        OIDC_ISSUER: /mnt/secrets-store/issuer
        OIDC_CLIENT_ID: /mnt/secrets-store/client-id
        OIDC_CLIENT_SECRET: /mnt/secrets-store/client-secret

api:
  extraVolumes:
    - name: oidc-csi
      csi:
        driver: secrets-store.csi.k8s.io
        readOnly: true
        volumeAttributes:
          secretProviderClass: "oidc"
  extraVolumeMounts:
    - name: oidc-csi
      mountPath: /mnt/secrets-store
      readOnly: true
```

Any of the OIDC string options can be supplied this way. The same `<NAME>_FILE`
convention works for any config value (for example `SECRET_KEY_FILE`) via
`api.extraEnvFrom` or `env`.

Setting `oidc.enabled=true` requires a value (inline or via `files`) for
`issuer`, the client id, and the client secret. Leave the endpoint overrides
(`authorizeUrl`, `tokenUrl`, `userinfoUrl`, `jwksUrl`) empty to use issuer
discovery.

### Admins from an OIDC role

Instead of listing `adminEmails`, grant god-mode admin from a role in the
provider's token. Set `oidc.adminRole` to the role value (for Microsoft Entra,
create an app role and assign users/groups to it; it arrives in the `roles`
claim). Membership is full-synced on each login: the role grants admin, its
absence removes it. Set `setupDone: true` so the first admin can sign in via SSO
before any admin exists (the setup wizard is otherwise shown).

```yaml
provision:
  enabled: true
  setupDone: true
  auth:
    oidc:
      enabled: true
      adminRole: "PlaneInstanceAdmin"
      files:
        OIDC_ISSUER: /mnt/secrets-store/issuer
        OIDC_CLIENT_ID: /mnt/secrets-store/client-id
        OIDC_CLIENT_SECRET: /mnt/secrets-store/client-secret
```

### Provision a workspace and join it on SSO login

Set `provision.workspace.slug` to create that workspace at startup and add every
OIDC user to it on login, so a first-time user lands in it instead of the
onboarding wizard. `provision.workspace.name` defaults to the slug.
`provision.workspace.autoJoinRole` sets the role for new memberships (20 admin,
15 member, 5 guest; default 15). Memberships are only ever added: an existing
membership is never removed or downgraded.

One slug drives both, so the join target cannot point at a workspace that does
not exist.

A workspace that already carries this slug is adopted untouched, keeping its
owner, name and visibility. A newly created one is owned by an inactive bot
user, because an install whose admins come from `oidc.adminRole` has no human
user at startup and the owner field grants no permissions of its own. Do not
delete that bot account: the owner foreign key cascades, so removing it would
delete the workspace with it.

### Service users

`provision.serviceUsers` declares bot accounts that other systems use through
the API. At every API start each one is created or brought back in line: a bot
user with no usable password, a member of the workspace and of the listed
projects. An account an entry no longer lists is kept. A project listed before
it exists is skipped with a warning and joined on a later start. An email that
belongs to a person's account is refused, so an entry can never take over a
human login.

The other system reaches its account in one of two ways.

#### With an identity provider token (`clientId`)

The other system asks the identity provider for an access token for this API
and sends it as `Authorization: Bearer <token>`. The token's client id (the
`azp` claim, or `appid` in Entra v1 tokens) picks the account. Nothing secret
is stored in Paperplane or in the deployment, and nothing has to be rotated.
Only app tokens are accepted: a token issued on behalf of a person carries
`scp` and is refused.

```yaml
provision:
  workspace:
    slug: inomo
  serviceUsers:
    - name: marmot
      projects: [ISFUN]
      clientId: 11111111-1111-1111-1111-111111111111   # the other system's app
  serviceUserTokens:
    issuer: https://login.microsoftonline.com/<tenant-id>/v2.0
    audience: 22222222-2222-2222-2222-222222222222    # this API's app
    role: ServiceUser
```

In Microsoft Entra, once, on this API's app registration:

1. Under **Expose an API**, set the Application ID URI (for example
   `api://<client-id>`).
2. Under **App roles**, add a role with the value `ServiceUser` that
   applications can be assigned.
3. In the **Manifest**, set `accessTokenAcceptedVersion` (or
   `requestedAccessTokenVersion`) to `2`, so tokens carry the v2 issuer above
   and the client id as `aud`.
4. Under **API permissions** of the other system's app registration, add this
   API's `ServiceUser` application permission and grant admin consent.

The other system then uses the client credentials flow with the scope
`api://<client-id>/.default`. With a workload identity federated credential
(as on Kubernetes) it holds no secret either.

#### With a mounted API token (`tokenFile`)

The account holds exactly the API token in its `tokenFile`. The token is read
from a mounted file, so it can come from the same secret the other system
reads, and nobody copies it by hand. Changing the file rotates it on the next
start. Tokens the account was given by other means are left alone. Switching an
entry to `clientId` deactivates the token it was given this way.

```yaml
provision:
  serviceUsers:
    - name: marmot
      projects: [ISFUN]
      tokenFile: /mnt/secrets-store/marmot-token
api:
  extraVolumes:
    - name: service-users
      csi:
        driver: secrets-store.csi.k8s.io
        readOnly: true
        volumeAttributes:
          secretProviderClass: paperplane-service-users
  extraVolumeMounts:
    - name: service-users
      mountPath: /mnt/secrets-store
      readOnly: true
```

### Outgoing email through Microsoft 365

Set `provision.email.transport: ms365` to send all email through Microsoft
Graph instead of SMTP. The mailbox in `from` sends the mail. The Entra app
registration needs the `Mail.Send` application permission. The service desk
uses the same app registration. Limit its mailbox access to the sender and the
service desk mailboxes with Exchange Online RBAC for Applications.

```yaml
provision:
  enabled: true
  email:
    transport: ms365
    from: "Plane <plane@acme.com>"
    ms365:
      tenantId: "<tenant-id>"
      clientId: "<client-id>"
    files:
      MS365_CLIENT_SECRET: /mnt/secrets-store/ms365-client-secret
```

Graph saves each sent message in the Sent Items folder of the sender mailbox.
Add a retention policy to that mailbox if you do not want to keep them.

## Custom Ingress Routes

If you are planning to use 3rd party ingress providers, here is the available route configuration

| Host                    |     Path     | Service                                 | Required                                                                    |
| ----------------------- | :----------: | --------------------------------------- | :-------------------------------------------------------------------------- |
| plane.example.com       |      /       | <http://plane-app-web.plane:3000>       | Yes                                                                         |
| plane.example.com       |  /spaces/\*  | <http://plane-app-space.plane:3000>     | Yes                                                                         |
| plane.example.com       | /god-mode/\* | <http://plane-app-admin.plane:3000>     | Yes                                                                         |
| plane.example.com       |   /live/\*   | <http://plane-app-live.plane:3000>      | Yes                                                                         |
| plane.example.com       |   /api/\*    | <http://plane-app-api.plane:8000>       | Yes                                                                         |
| plane.example.com       |   /auth/\*   | <http://plane-app-api.plane:8000>       | Yes                                                                         |
| plane.example.com       | /uploads/\*  | <http://plane-app-minio.plane:9000>     | Yes, if using local setup or `minio.externalProxy` (then the external store) |
| plane-minio.example.com |      /       | <http://plane-app-minio.plane:9090>     | (Optional) if using local setup, this will enable minio console access      |
| plane-mq.example.com    |      /       | <http://plane-app-rabbitmq.plane:15672> | (Optional) if using local setup, this will enable management console access |
