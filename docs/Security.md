# HTTPS and gateway credentials

The supplied Lambda and Fargate templates accept public traffic on HTTPS port 443. The Fargate target group still uses HTTP inside the VPC, restricted to the load balancer security group. Clients must connect to the certificate hostname.

## Request an ACM certificate

1. **Navigate to AWS Certificate Manager (ACM):**  
   In the AWS Management Console, go to ACM in the region where your ALB is deployed.

2. **Request the Certificate:**  
   - Click on **"Request a certificate"**.
   - Choose **"Request a public certificate"** (or a private one if using a private CA).
   - Enter your domain names (e.g., `example.com`, `*.example.com`).
   - Complete the validation (via DNS or email). DNS validation is generally preferred for automation purposes.

3. **Certificate Validation:**  
   Ensure that the certificate status becomes **"Issued"** before proceeding.

## Migrate an existing stack

1. Build the patched ARM64 image and push it to private ECR in the stack account and region. Record the digest of the single-platform image. Use a CloudFormation change set to review the new listener, security group and image before deployment.
2. Provide the ECR repository name and image digest alongside the certificate ARN, its DNS name and the API key secret ARN. See the [deployment instructions](../README.md).
3. Point the DNS name at the load balancer. Verify certificate trust and the hostname from a client. Configure clients with the HTTPS base URL before sending any credentials.
4. Retire old HTTP listeners and close any separate port 80 ingress rules. Rotate credentials that crossed an unencrypted connection. Restart the Lambda environments or replace the ECS tasks so they load the new values.

Keep credentials out of source control, build arguments and logs. A missing or blank key prevents startup. Legacy Parameter Store deployments take precedence over Secrets Manager, followed by the local API_KEY environment variable. A failed configured lookup stops startup.
